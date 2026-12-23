"""Copy a few saved Vega pages of products WITHOUT a size into data/samples_for_claude,
so the parser can be fixed for those categories. Reads only local files and the database;
sends nothing to the store.

Put this file in C:\\roomvision\\backend and run:   python export_samples.py
"""
import shutil
from pathlib import Path

from sqlalchemy import create_engine, text

from app import config
from scraper.polite_http import cache_path_for
from scraper.vega import CACHE_DIR

OUT = config.DATA_DIR / "samples_for_claude"
OUT.mkdir(parents=True, exist_ok=True)
engine = create_engine(config.DATABASE_URL)

with engine.connect() as conn:
    rows = conn.execute(text("""
        SELECT c.slug, p.external_id, p.product_url,
               row_number() OVER (PARTITION BY c.slug ORDER BY p.external_id) AS n
        FROM products p JOIN categories c ON c.id = p.category_id
        WHERE p.width_cm IS NULL AND c.slug <> 'sofa'""")).all()
    counts = conn.execute(text("""
        SELECT c.slug, count(*) AS total, count(p.width_cm) AS with_size
        FROM products p JOIN categories c ON c.id = p.category_id
        GROUP BY c.slug ORDER BY c.slug""")).all()

copied = 0
for slug, ext_id, url, n in rows:
    if n > 2:
        continue
    src = cache_path_for(CACHE_DIR, url, "pages")
    if src.exists():
        shutil.copy(src, OUT / f"{slug}_{ext_id}.html")
        copied += 1

print("Products per category (with a size / total):")
for slug, total, with_size in counts:
    print(f"  {slug:20s} {with_size:4d} / {total}")
print(f"\n{copied} pages copied to {OUT}")
