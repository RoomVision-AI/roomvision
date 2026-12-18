"""Save parsed products into the database. Not specific to Vega: every store's parser
produces the same ParsedProduct, and this module stores it.

What one import does, per product:
  * products:        insert, or update the existing row (same store + store product number);
                     dimensions the team corrected by hand (dimensions_source='manual') are kept
  * product_prices:  a new row ONLY if price / regular price / promo end differ from the latest
  * product_images:  new photos added; known photos keep their row
  * product_styles:  the store's style, as source='store'
and for the run as a whole: one import_runs row with counts and status.
"""
from __future__ import annotations

import json
import logging

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

log = logging.getLogger(__name__)


def start_run(engine: Engine, retailer_id: str, source_type: str = "scrape") -> str:
    with engine.begin() as conn:
        return str(conn.execute(text(
            "INSERT INTO import_runs (retailer_id, source_type) VALUES (:r, :s) RETURNING id"),
            {"r": retailer_id, "s": source_type}).scalar_one())


def finish_run(engine: Engine, run_id: str, status: str, seen: int, new: int, changed: int,
               error: str | None = None) -> None:
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE import_runs SET status = :st, finished_at = now(), items_seen = :seen,
                   items_new = :new, items_changed = :changed, error = :err
            WHERE id = :id"""), {"st": status, "seen": seen, "new": new, "changed": changed,
                                 "err": error, "id": run_id})


def retailer_id(engine: Engine, name: str) -> str:
    with engine.connect() as conn:
        rid = conn.execute(text("SELECT id FROM retailers WHERE name = :n"), {"n": name}).scalar()
    if rid is None:
        raise SystemExit(f"Store '{name}' is not in the retailers table. Run seeds/catalog_seed.sql.")
    return str(rid)


def category_ids(conn: Connection) -> dict[str, str]:
    return {slug: str(cid) for slug, cid in conn.execute(text("SELECT slug, id FROM categories"))}


def ensure_category(conn: Connection, slug: str, categories: dict[str, str]) -> str:
    """Create a furniture category the first time a store's folder is imported,
    e.g. 'coffee-tables' -> 'Coffee tables', under the 'furniture' group."""
    if slug in categories:
        return categories[slug]
    name = slug.replace("-", " ").replace("_", " ").strip().capitalize()
    cid = conn.execute(text("""
        INSERT INTO categories (slug, name, kind, parent_id)
        VALUES (:s, :n, 'furniture', (SELECT id FROM categories WHERE slug = 'furniture'))
        ON CONFLICT (slug) DO UPDATE SET slug = EXCLUDED.slug RETURNING id"""), {"s": slug, "n": name}).scalar_one()
    categories[slug] = str(cid)
    return categories[slug]


def save_product(conn: Connection, retailer: str, run_id: str, p, categories: dict[str, str]) -> str:
    """Store one ParsedProduct. Returns 'new', 'changed' or 'unchanged'."""
    if not p.category_slug:
        raise ValueError("the product's address has no category folder")
    ensure_category(conn, p.category_slug, categories)

    before = conn.execute(text("""
        SELECT id, name, availability, width_cm, depth_cm, height_cm, is_active
        FROM products WHERE retailer_id = :r AND external_id = :e"""),
        {"r": retailer, "e": p.external_id}).mappings().first()

    has_dims = p.width_cm is not None
    product_id = str(conn.execute(text("""
        INSERT INTO products (retailer_id, external_id, category_id, name, brand, product_url,
                              width_cm, depth_cm, height_cm, dimensions_source, specs,
                              availability, is_active, last_seen_at)
        VALUES (:r, :e, :c, :name, :brand, :url, :w, :d, :h, :dsrc, CAST(:specs AS jsonb),
                :avail, true, now())
        ON CONFLICT (retailer_id, external_id) DO UPDATE SET
            category_id  = EXCLUDED.category_id,
            name         = EXCLUDED.name,
            brand        = EXCLUDED.brand,
            product_url  = EXCLUDED.product_url,
            specs        = EXCLUDED.specs,
            availability = EXCLUDED.availability,
            is_active    = true,
            last_seen_at = now(),
            -- never overwrite dimensions the team corrected by hand
            width_cm  = CASE WHEN products.dimensions_source = 'manual' THEN products.width_cm  ELSE EXCLUDED.width_cm  END,
            depth_cm  = CASE WHEN products.dimensions_source = 'manual' THEN products.depth_cm  ELSE EXCLUDED.depth_cm  END,
            height_cm = CASE WHEN products.dimensions_source = 'manual' THEN products.height_cm ELSE EXCLUDED.height_cm END,
            dimensions_source = CASE WHEN products.dimensions_source = 'manual' THEN 'manual'
                                     ELSE EXCLUDED.dimensions_source END
        RETURNING id"""), {
        "r": retailer, "e": p.external_id, "c": categories[p.category_slug], "name": p.name,
        "brand": p.brand, "url": p.url, "w": p.width_cm, "d": p.depth_cm, "h": p.height_cm,
        "dsrc": "spec_table" if has_dims else None,
        "specs": json.dumps({**p.specs, "_model": p.model}, ensure_ascii=False),
        "avail": p.availability}).scalar_one())

    changed = False
    if before is not None:
        old = (before["name"], before["availability"], _f(before["width_cm"]), _f(before["depth_cm"]),
               _f(before["height_cm"]), before["is_active"])
        new = (p.name, p.availability, p.width_cm, p.depth_cm, p.height_cm, True)
        changed = old != new

    # price: only a new observation when something differs from the latest one
    latest = conn.execute(text("""
        SELECT price_amd, regular_price_amd, promo_until FROM product_current_price
        WHERE product_id = :id"""), {"id": product_id}).first()
    current = (p.price_amd, p.regular_price_amd, p.promo_until)
    if latest is None or tuple(latest) != current:
        conn.execute(text("""
            INSERT INTO product_prices (product_id, price_amd, regular_price_amd, promo_until, import_run_id)
            VALUES (:id, :p, :rp, :pu, :run)"""),
            {"id": product_id, "p": p.price_amd, "rp": p.regular_price_amd, "pu": p.promo_until,
             "run": run_id})
        changed = changed or latest is not None

    # images: add new ones; update the gallery order of known ones
    for img in p.images:
        inserted = conn.execute(text("""
            INSERT INTO product_images (product_id, source_url, position, view_type, import_run_id)
            VALUES (:id, :u, :pos, :vt, :run)
            ON CONFLICT (product_id, source_url) DO UPDATE SET position = EXCLUDED.position
            RETURNING (xmax = 0)"""),
            {"id": product_id, "u": img.url, "pos": img.position, "vt": img.view_type,
             "run": run_id}).scalar_one()
        changed = changed or (inserted and before is not None)

    # the store's own style label
    if p.style_code:
        conn.execute(text("""
            DELETE FROM product_styles WHERE product_id = :id AND source = 'store' AND style_code <> :s"""),
            {"id": product_id, "s": p.style_code})
        conn.execute(text("""
            INSERT INTO product_styles (product_id, style_code, source) VALUES (:id, :s, 'store')
            ON CONFLICT DO NOTHING"""), {"id": product_id, "s": p.style_code})

    if before is None:
        return "new"
    return "changed" if changed else "unchanged"


def deactivate_missing(engine: Engine, retailer: str, category_slug: str, live_urls: list[str]) -> int:
    """Products of this store and category that are no longer in the store's sitemap are
    marked inactive (never deleted: old plans point to them). Refuses if the list looks broken."""
    with engine.begin() as conn:
        active = conn.execute(text("""
            SELECT count(*) FROM products p JOIN categories c ON c.id = p.category_id
            WHERE p.retailer_id = :r AND c.slug = :c AND p.is_active"""),
            {"r": retailer, "c": category_slug}).scalar_one()
        if active and len(live_urls) < 0.5 * active:
            log.warning("sitemap lists %d products but %d are active: not deactivating anything",
                        len(live_urls), active)
            return 0
        return conn.execute(text("""
            UPDATE products p SET is_active = false
            FROM categories c
            WHERE c.id = p.category_id AND p.retailer_id = :r AND c.slug = :c
              AND p.is_active AND NOT (p.product_url = ANY(:urls))"""),
            {"r": retailer, "c": category_slug, "urls": live_urls}).rowcount


def _f(v):
    return None if v is None else float(v)
