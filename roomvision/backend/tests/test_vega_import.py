"""Database import tests. They need an EMPTY, THROW-AWAY Postgres database:

    set TEST_DATABASE_URL=postgresql+psycopg://postgres:pw@localhost:5432/rv_test

They are skipped when TEST_DATABASE_URL is not set. They DELETE EVERYTHING in that
database, so they refuse to run on Supabase or on a database whose name lacks 'test'.
"""
import os
from pathlib import Path

import pytest

DB_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL not set")

BACKEND = Path(__file__).resolve().parents[1]
FIX = Path(__file__).parent / "fixtures" / "vega"


@pytest.fixture()
def engine():
    from sqlalchemy import create_engine, text
    assert "supabase" not in DB_URL and "test" in DB_URL.rsplit("/", 1)[-1], \
        "refusing: TEST_DATABASE_URL must be a throw-away database with 'test' in its name"
    eng = create_engine(DB_URL)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
        for n in ["0001_catalog", "0002_projects", "0003_plans", "0004_jobs", "0005_paint", "0006_room_types"]:
            conn.exec_driver_sql((BACKEND / "migrations" / "sql" / f"{n}_up.sql").read_text(encoding="utf-8"))
        conn.exec_driver_sql((BACKEND / "seeds" / "catalog_seed.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture()
def store_pages(tmp_path, monkeypatch):
    """Put the 3 real pages where the importer expects saved pages."""
    from scraper import vega
    from scraper.polite_http import cache_path_for
    from scraper.vega_parser import parse_product_page
    monkeypatch.setattr(vega, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(vega, "URL_LIST", tmp_path / "sofa_urls.txt")
    urls = {}
    for name in ["alyaska", "angel1", "angel2"]:
        html = (FIX / f"{name}.html").read_text(encoding="utf-8")
        url = parse_product_page(html, "x").url
        path = cache_path_for(tmp_path, url, "pages")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html, encoding="utf-8")
        urls[name] = (url, path)
    (tmp_path / "sofa_urls.txt").write_text("\n".join(u for u, _ in urls.values()), encoding="utf-8")
    return urls


def q(engine, sql, **kw):
    from sqlalchemy import text
    with engine.connect() as conn:
        return conn.execute(text(sql), kw).all()


def test_first_import_creates_everything(engine, store_pages):
    from scraper import vega
    r = vega.import_pages(engine)
    assert (r["status"], r["seen"], r["new"]) == ("succeeded", 3, 3)
    assert q(engine, "SELECT count(*) FROM products")[0][0] == 3
    assert q(engine, "SELECT price_amd FROM product_current_price cp JOIN products p ON p.id = cp.product_id "
                     "WHERE p.external_id = '302901'")[0][0] == 299_500
    assert q(engine, "SELECT count(*) FROM product_styles WHERE source = 'store' AND style_code = 'modern'")[0][0] == 3
    assert q(engine, "SELECT count(*) FROM product_images")[0][0] == 15 + 18 + 16
    run = q(engine, "SELECT status, items_seen, items_new, items_changed FROM import_runs")[0]
    assert tuple(run) == ("succeeded", 3, 3, 0)
    # every price and photo points back to the run that brought it in
    assert q(engine, "SELECT count(*) FROM product_prices WHERE import_run_id IS NULL")[0][0] == 0


def test_second_import_changes_nothing(engine, store_pages):
    from scraper import vega
    vega.import_pages(engine)
    r = vega.import_pages(engine)
    assert (r["unchanged"], r["new"], r["changed"]) == (3, 0, 0)
    assert q(engine, "SELECT count(*) FROM product_prices")[0][0] == 3      # no duplicate prices
    assert q(engine, "SELECT count(*) FROM import_runs")[0][0] == 2


def test_price_change_adds_history(engine, store_pages):
    from scraper import vega
    vega.import_pages(engine)
    url, path = store_pages["alyaska"]
    html = path.read_text(encoding="utf-8").replace('data-special-unit="299500"', 'data-special-unit="279000"')
    path.write_text(html, encoding="utf-8")
    r = vega.import_pages(engine)
    assert r["changed"] == 1 and r["unchanged"] == 2
    history = q(engine, "SELECT price_amd FROM product_prices pp JOIN products p ON p.id = pp.product_id "
                        "WHERE p.external_id = '302901' ORDER BY observed_at")
    assert [h[0] for h in history] == [299_500, 279_000]


def test_hand_corrected_dimensions_are_kept(engine, store_pages):
    from sqlalchemy import text
    from scraper import vega
    vega.import_pages(engine)
    with engine.begin() as conn:
        conn.execute(text("UPDATE products SET width_cm = 212, dimensions_source = 'manual' "
                          "WHERE external_id = '302901'"))
    vega.import_pages(engine)
    assert q(engine, "SELECT width_cm, dimensions_source FROM products WHERE external_id = '302901'")[0] == (212, "manual")


def test_product_gone_from_sitemap_becomes_inactive(engine, store_pages, tmp_path):
    from scraper import vega
    vega.import_pages(engine)
    keep = [store_pages["alyaska"][0], store_pages["angel1"][0]]
    (tmp_path / "sofa_urls.txt").write_text("\n".join(keep), encoding="utf-8")
    r = vega.import_pages(engine)
    assert r["deactivated"] == 1
    assert q(engine, "SELECT is_active FROM products WHERE external_id = '344275'")[0][0] is False
    assert q(engine, "SELECT count(*) FROM products")[0][0] == 3          # never deleted


def test_broken_layout_fails_the_run_and_changes_nothing(engine, store_pages):
    from scraper import vega
    vega.import_pages(engine)
    for url, path in store_pages.values():
        path.write_text("<html><body>New website design</body></html>", encoding="utf-8")
    r = vega.import_pages(engine)
    assert r["status"] == "failed" and r["failed"] == 3 and r["deactivated"] == 0
    assert q(engine, "SELECT count(*) FROM products WHERE is_active")[0][0] == 3
    assert q(engine, "SELECT count(*) FROM product_prices")[0][0] == 3
    assert q(engine, "SELECT status FROM import_runs ORDER BY started_at DESC LIMIT 1")[0][0] == "failed"


# ---------- photo download (fake local store serving images) ----------

def _jpeg(color):
    import io
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (300, 200), color)
    ImageDraw.Draw(im).rectangle([80, 60, 220, 160], fill=(90, 80, 70))
    buf = io.BytesIO()
    im.save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture()
def image_store(engine, store_pages, tmp_path, monkeypatch):
    """Import the 3 pages, then point their photo addresses at a local fake store."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from sqlalchemy import text
    from scraper import vega
    from scraper.polite_http import PoliteClient

    hits = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            if self.path == "/robots.txt":
                body, status = b"User-agent: *\nDisallow: /admin\n", 200
            elif "int" in self.path.lower():
                body, status = _jpeg((190, 170, 140)), 200          # room scene
            else:
                body, status = _jpeg((252, 252, 252)), 200          # studio shot
            self.send_response(status); self.end_headers(); self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    vega.import_pages(engine)
    with engine.begin() as conn:
        conn.execute(text("UPDATE product_images SET source_url = replace(source_url, 'https://vega.am', :b)"),
                     {"b": base})
    monkeypatch.setattr(vega, "DATA_DIR", tmp_path)          # same layout as the real one:
    client = PoliteClient(base, tmp_path / "raw" / "vega",    # data/raw/vega/images/...
                          contact="team@example.com", delay_s=0)
    yield client, hits
    srv.shutdown()


def test_images_downloaded_and_classified(engine, image_store):
    from scraper import vega
    client, hits = image_store
    counts = vega.download_images(engine, client)
    useful = q(engine, "SELECT count(*) FROM product_images WHERE view_type <> 'detail'")[0][0]
    assert counts["saved"] == useful and counts["failed"] == 0
    # info pictures are not downloaded
    assert q(engine, "SELECT count(*) FROM product_images WHERE view_type = 'detail' AND storage_path IS NOT NULL")[0][0] == 0
    # studio shots recognised, room scenes kept
    assert q(engine, "SELECT count(*) FROM product_images WHERE view_type = 'product_white_bg'")[0][0] > 0
    assert q(engine, "SELECT count(*) FROM product_images WHERE view_type = 'room_scene' AND storage_path IS NOT NULL")[0][0] == 3
    row = q(engine, "SELECT storage_path, width_px FROM product_images WHERE storage_path IS NOT NULL LIMIT 1")[0]
    assert row[0].startswith("raw/vega/images/") and row[1] == 300


def test_images_continue_after_stop(engine, image_store):
    from scraper import vega
    client, hits = image_store
    vega.download_images(engine, client, limit=5)             # "stopped" after 5
    first = len([h for h in hits if h != "/robots.txt"])
    counts = vega.download_images(engine, client)              # run again
    second = len([h for h in hits if h != "/robots.txt"]) - first
    useful = q(engine, "SELECT count(*) FROM product_images WHERE view_type <> 'detail'")[0][0]
    assert first == 5 and second == useful - 5                  # nothing downloaded twice
    assert vega.download_images(engine, client)["saved"] == 0   # third run: nothing left


# ---------- catalog cutouts ----------

def test_catalog_cutouts_pick_full_photo_and_record_it(engine, store_pages, tmp_path):
    import cv2
    from sqlalchemy import text
    from render.cutouts import build_cutouts
    from scraper import vega
    from tests.test_render import studio_photo

    vega.import_pages(engine)
    imgdir = tmp_path / "raw" / "vega" / "images"
    imgdir.mkdir(parents=True, exist_ok=True)
    full = studio_photo()
    cv2.imwrite(str(imgdir / "full.jpg"), full)
    cv2.imwrite(str(imgdir / "cropped.jpg"), full[:, 300:])
    with engine.begin() as conn:
        conn.execute(text("UPDATE product_images SET view_type = 'detail'"))
        conn.execute(text("""
            INSERT INTO product_images (product_id, source_url, position, view_type, storage_path)
            SELECT id, 'test://c/' || id, 0, 'product_white_bg', 'raw/vega/images/cropped.jpg' FROM products
            UNION ALL
            SELECT id, 'test://f/' || id, 1, 'product_white_bg', 'raw/vega/images/full.jpg' FROM products"""))
    results = build_cutouts(engine, tmp_path, "Vega")
    assert len(results) == 3
    rows = q(engine, "SELECT position FROM product_images WHERE cutout_path IS NOT NULL ORDER BY 1")
    assert [r[0] for r in rows] == [1, 1, 1]                  # the full photo, never the cropped one
    assert (tmp_path / "cutouts" / "vega" / "302901.png").exists()
    assert build_cutouts(engine, tmp_path, "Vega") == []       # second run: nothing to do
    assert len(build_cutouts(engine, tmp_path, "Vega", redo=True)) == 3


def test_new_category_is_created_on_import(engine, tmp_path, monkeypatch):
    """A page from another Vega folder (here: armchairs) creates its category under 'furniture'."""
    from scraper import vega
    from scraper.polite_http import cache_path_for
    from scraper.vega_parser import parse_product_page
    monkeypatch.setattr(vega, "CACHE_DIR", tmp_path)
    html = (FIX / "alyaska.html").read_text(encoding="utf-8")
    html = html.replace("/sofas/", "/armchairs/").replace('name="product_id" value="302901"', 'name="product_id" value="999001"')
    url = parse_product_page(html, "x").url
    assert "/armchairs/" in url
    path = cache_path_for(tmp_path, url, "pages")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    (tmp_path / "urls_armchairs.txt").write_text(url, encoding="utf-8")
    r = vega.import_pages(engine, category="armchairs")
    assert r["new"] == 1 and r["status"] == "succeeded"
    row = q(engine, """SELECT c.slug, c.name, c.kind, parent.slug FROM products p JOIN categories c ON c.id = p.category_id
                       JOIN categories parent ON parent.id = c.parent_id WHERE p.external_id = '999001'""")[0]
    assert tuple(row) == ("armchairs", "Armchairs", "furniture", "furniture")
