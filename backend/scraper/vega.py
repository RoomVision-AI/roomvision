"""Vega (vega.am): find sofa pages through the sitemap, save them locally, import them.

Usage (from C:\\roomvision\\backend, venv active):
    python -m scraper.vega discover                 # read the sitemap, list sofa addresses
    python -m scraper.vega fetch --limit 3          # download 3 sofa pages (0 = all of them)
    python -m scraper.vega fetch --limit 0 --refresh   # download all again (price update)
    python -m scraper.vega import                   # read the saved pages into the database
    python -m scraper.vega images                   # download product photos (can be stopped
                                                    # and restarted: it continues where it was)

Downloading and importing are separate on purpose: the parser can be improved and re-run
on the saved pages without contacting the store again.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

from scraper.polite_http import BlockedByRules, PoliteClient, StoreAskedUsToStop, cache_path_for

BACKEND_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_DIR / ".env")

BASE_URL = os.environ.get("VEGA_BASE_URL", "https://vega.am")
DATA_DIR = Path(os.environ.get("RV_DATA_DIR", BACKEND_DIR.parent / "data"))
CACHE_DIR = DATA_DIR / "raw" / "vega"
URL_LIST = CACHE_DIR / "sofa_urls.txt"          # the sofa list (kept from before)
SOFA_SEGMENT = "/sofas/"          # e.g. /furniture-interior/living-room-furniture/sofas/...
DEFAULT_CATEGORY = "sofas"
RETAILER_NAME = "Vega"
NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
SITEMAP_MAX_AGE_S = 24 * 3600      # the sitemap is reused for a day
SITEMAP_TIMEOUT_S = 90             # the product sitemaps are large (~17,800 addresses)

log = logging.getLogger("vega")


def make_client() -> PoliteClient:
    return PoliteClient(BASE_URL, CACHE_DIR, contact=os.environ.get("SCRAPER_CONTACT", ""),
                        delay_s=float(os.environ.get("SCRAPER_DELAY_S", "3")))


def _locs(xml_bytes: bytes) -> list[str]:
    root = ET.fromstring(xml_bytes)
    return [el.text.strip() for el in root.iterfind(".//sm:loc", NS) if el.text]


def all_product_urls(client: PoliteClient) -> list[str]:
    """Every product address in Vega's sitemap (sitemaps are reused for a day)."""
    index = client.get(BASE_URL + "/sitemap.xml", kind="sitemaps",
                       max_age_s=SITEMAP_MAX_AGE_S, timeout_s=SITEMAP_TIMEOUT_S)
    if index.status != 200:
        raise SystemExit(f"sitemap.xml answered {index.status}")
    product_maps = [u for u in _locs(index.path.read_bytes()) if "sitemap-products" in u]
    log.info("product sitemaps: %d", len(product_maps))

    all_urls: list[str] = []
    for sm in product_maps:
        res = client.get(sm, kind="sitemaps", max_age_s=SITEMAP_MAX_AGE_S, timeout_s=SITEMAP_TIMEOUT_S)
        if res.status == 200:
            all_urls += _locs(res.path.read_bytes())
    return all_urls


def url_list_path(category: str = DEFAULT_CATEGORY) -> Path:
    return URL_LIST if category == DEFAULT_CATEGORY else CACHE_DIR / f"urls_{category}.txt"


def discover(client: PoliteClient, category: str = DEFAULT_CATEGORY) -> list[str]:
    """Read the sitemap and keep the product pages of one category folder (default: sofas)."""
    all_urls = all_product_urls(client)
    segment = f"/{category}/"
    found = sorted({u for u in all_urls if segment in urlsplit(u).path})
    english = [u for u in found if urlsplit(u).path.startswith("/en/")]

    print(f"Product addresses in the sitemap: {len(all_urls)}")
    print(f"'{category}' addresses: {len(found)} (English /en/: {len(english)})")
    chosen = english or found
    if not chosen:
        print("No sofa addresses found. First 5 product addresses, to adjust the filter:")
        for u in all_urls[:5]:
            print("   ", u)
        return []
    path = url_list_path(category)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(chosen) + "\n", encoding="utf-8")
    print(f"Saved the list to {path}")
    for u in chosen[:5]:
        print("   ", u)
    return chosen


FURNITURE_ROOT = "/furniture-interior/"
SAMPLE_DIR = CACHE_DIR / "samples"


def category_counts(urls: list[str]) -> list[tuple[str, int, str]]:
    """(category path, number of products, one example address), biggest first."""
    by_cat: dict[str, list[str]] = {}
    for u in urls:
        path = urlsplit(u).path
        if not path.startswith(FURNITURE_ROOT) or path.startswith("/en/"):
            continue
        cat = path.rsplit("/", 1)[0] + "/"
        by_cat.setdefault(cat, []).append(u)
    return sorted(((c, len(v), sorted(v)[0]) for c, v in by_cat.items()), key=lambda t: -t[1])


def categories(client: PoliteClient, sample: bool, min_products: int = 5) -> None:
    """List Vega's furniture categories; with sample=True also save one page of each
    (as data/raw/vega/samples/<category>.html) so the parser can be extended for them."""
    cats = category_counts(all_product_urls(client))
    print(f"{'products':>8}  category")
    for cat, n, _ in cats:
        print(f"{n:>8}  {cat}")
    if not sample:
        return
    chosen = [(c, n, ex) for c, n, ex in cats if n >= min_products and SOFA_SEGMENT not in c]
    print(f"\nSaving one sample page for {len(chosen)} categories (about {len(chosen) * 3.5:.0f} s) ...")
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    for cat, n, example in chosen:
        try:
            res = client.get(example, kind="pages")
        except BlockedByRules as exc:
            print("   skipped:", exc)
            continue
        if res.status == 200:
            name = cat.strip("/").replace("/", "__") + ".html"
            (SAMPLE_DIR / name).write_bytes(res.path.read_bytes())
            print(f"   saved {name}")
    print(f"\nDone. Zip the folder {SAMPLE_DIR} and send it.")


def _url_list(category: str = DEFAULT_CATEGORY) -> list[str]:
    path = url_list_path(category)
    if not path.exists():
        raise SystemExit(f"Run 'python -m scraper.vega discover --category {category}' first.")
    return [u for u in path.read_text(encoding="utf-8").split() if u]


def fetch(client: PoliteClient, limit: int, refresh: bool = False, category: str = DEFAULT_CATEGORY) -> None:
    urls = _url_list(category)
    if limit > 0:
        urls = urls[:limit]
    saved = 0
    for i, url in enumerate(urls, 1):
        try:
            res = client.get(url, kind="pages", refresh=refresh)
        except BlockedByRules as exc:
            print(f"[{i}/{len(urls)}] skipped: {exc}")
            continue
        state = "already saved" if res.from_cache else f"downloaded ({res.status})"
        print(f"[{i}/{len(urls)}] {state}: {url}\n          -> {res.path}")
        saved += res.status == 200
    print(f"\nDone. {saved} page(s) on disk, {client.requests_made} request(s) sent to the store.")


def import_pages(engine, deactivate: bool = True, category: str = DEFAULT_CATEGORY) -> dict:
    """Parse every saved page of one category and store it. Returns the run's counts."""
    from scraper.importer import category_ids, deactivate_missing, finish_run, retailer_id, save_product, start_run
    from scraper.vega_parser import ParseError, parse_product_page

    urls = _url_list(category)
    retailer = retailer_id(engine, RETAILER_NAME)
    run_id = start_run(engine, retailer)
    with engine.connect() as conn:
        categories = category_ids(conn)

    counts, problems, unknown_styles = Counter(), [], Counter()
    slug_seen = None
    try:
        for url in urls:
            path = cache_path_for(CACHE_DIR, url, "pages")
            if not path.exists():
                continue                     # not downloaded yet
            counts["seen"] += 1
            try:
                product = parse_product_page(path.read_text(encoding="utf-8"), url)
                slug_seen = slug_seen or product.category_slug
                counts["sized"] += product.width_cm is not None
                with engine.begin() as conn:          # one transaction per product
                    result = save_product(conn, retailer, run_id, product, categories)
                counts[result] += 1
                for w in product.warnings:
                    print(f"   note ({product.external_id}): {w}")
                if product.store_style_raw and not product.style_code:
                    unknown_styles[product.store_style_raw] += 1
                print(f"{result:9} {product.external_id}  {product.price_amd:>9,} AMD  "
                      f"{product.width_cm}x{product.depth_cm}x{product.height_cm} cm  {product.name}")
            except (ParseError, ValueError) as exc:
                counts["failed"] += 1
                problems.append(f"{url}: {exc}")
                print(f"FAILED    {url}\n          {exc}")
    except Exception as exc:                 # unexpected crash: record it, then re-raise
        finish_run(engine, run_id, "failed", counts["seen"], counts["new"], counts["changed"], repr(exc))
        raise

    failed_run = counts["seen"] == 0 or counts["failed"] > counts["seen"] / 2
    status = "failed" if failed_run else "succeeded"
    finish_run(engine, run_id, status, counts["seen"], counts["new"], counts["changed"],
               "; ".join(problems[:5]) or None)
    deactivated = 0
    if status == "succeeded" and deactivate:
        deactivated = deactivate_missing(engine, retailer, slug_seen or category, urls)

    print(f"\nImport run {run_id}: {status}")
    print(f"  pages read {counts['seen']}, new {counts['new']}, changed {counts['changed']}, "
          f"unchanged {counts['unchanged']}, failed {counts['failed']}, marked inactive {deactivated}")
    if counts["seen"]:
        print(f"  with a size read from the page: {counts['sized']} of {counts['seen'] - counts['failed']}"
              f"  (the rest need sizes by hand, or wait for estimates)")
    if unknown_styles:
        print("  Vega styles not in STYLE_MAP yet:", dict(unknown_styles))
    keys = ["seen", "new", "changed", "unchanged", "failed"]
    return {**{k: counts[k] for k in keys}, "status": status, "run_id": run_id, "deactivated": deactivated}


# Photo types worth downloading. "detail" = Vega's info pictures (drawings, fabric close-ups):
# useful to a human checking sizes, useless for placing a sofa in a room.
USEFUL_VIEWS = ("unknown", "room_scene", "product_white_bg")


def download_images(engine, client: PoliteClient, limit: int = 0) -> Counter:
    """Download the photos not downloaded yet, save where each is, and mark white-background
    studio shots as view_type = 'product_white_bg'. Each photo is saved in its own
    transaction, so stopping (Ctrl+C) loses nothing."""
    from sqlalchemy import text
    from scraper.image_check import inspect_image

    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT i.id, i.source_url, i.view_type, p.external_id
            FROM product_images i
            JOIN products p ON p.id = i.product_id
            JOIN retailers r ON r.id = p.retailer_id
            WHERE r.name = :r AND p.is_active AND i.storage_path IS NULL
              AND i.view_type = ANY(:views)
            ORDER BY i.position, p.external_id   -- first photo of every sofa, then the second ...
        """), {"r": RETAILER_NAME, "views": list(USEFUL_VIEWS)}).all()
    if limit > 0:
        rows = rows[:limit]
    minutes = len(rows) * client.delay_s * 1.15 / 60
    print(f"{len(rows)} photo(s) to download, about {minutes:.0f} minute(s) at the polite pace.")

    counts = Counter()
    for n, (image_id, url, view_type, pid) in enumerate(rows, 1):
        try:
            res = client.get(url, kind="images")
        except BlockedByRules as exc:
            counts["skipped"] += 1
            print(f"[{n}/{len(rows)}] skipped: {exc}")
            continue
        info = inspect_image(res.path) if res.status == 200 else None
        if info is None:
            counts["failed"] += 1
            print(f"[{n}/{len(rows)}] FAILED ({res.status}) {url}")
            continue
        new_view = "product_white_bg" if view_type == "unknown" and info.white_background else view_type
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE product_images
                SET storage_path = :path, width_px = :w, height_px = :h, view_type = :vt
                WHERE id = :id"""), {
                "path": res.path.relative_to(DATA_DIR).as_posix(), "w": info.width,
                "h": info.height, "vt": new_view, "id": image_id})
        counts[new_view] += 1
        counts["saved"] += 1
        print(f"[{n}/{len(rows)}] {new_view:16} {pid}  white border {info.white_border_share:.0%}")

    print(f"\nDone. saved {counts['saved']} (white background {counts['product_white_bg']}, "
          f"room scene {counts['room_scene']}, other {counts['unknown']}), "
          f"failed {counts['failed']}, skipped {counts['skipped']}; "
          f"{client.requests_made} request(s) sent to the store.")
    return counts


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(prog="python -m scraper.vega")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("discover", help="find a category's pages in the sitemap")
    d.add_argument("--category", default=DEFAULT_CATEGORY, help="Vega folder name, e.g. armchairs")
    cats = sub.add_parser("categories", help="list furniture categories in the sitemap")
    cats.add_argument("--sample", action="store_true", help="also save one page per category")
    f = sub.add_parser("fetch", help="download sofa pages")
    f.add_argument("--limit", type=int, default=3, help="how many pages (0 = all)")
    f.add_argument("--refresh", action="store_true", help="download again even if saved")
    f.add_argument("--category", default=DEFAULT_CATEGORY)
    imp = sub.add_parser("import", help="read saved pages into the database")
    imp.add_argument("--category", default=DEFAULT_CATEGORY)
    pl = sub.add_parser("pipeline", help="discover + download + import + photos for one category")
    pl.add_argument("--category", required=True)
    im = sub.add_parser("images", help="download product photos")
    im.add_argument("--limit", type=int, default=0, help="how many photos (0 = all)")
    args = ap.parse_args(argv)

    if args.cmd == "import":
        from sqlalchemy import create_engine
        import_pages(create_engine(os.environ["DATABASE_URL"]), category=args.category)
        return 0
    client = make_client()
    try:
        if args.cmd == "categories":
            categories(client, args.sample)
        elif args.cmd == "images":
            from sqlalchemy import create_engine
            download_images(create_engine(os.environ["DATABASE_URL"]), client, args.limit)
        elif args.cmd == "discover":
            discover(client, args.category)
        elif args.cmd == "pipeline":
            from sqlalchemy import create_engine
            eng = create_engine(os.environ["DATABASE_URL"])
            if not discover(client, args.category):
                return 1
            fetch(client, 0, False, args.category)
            import_pages(eng, category=args.category)
            download_images(eng, client)
            print("\nNext: python -m render.cli cutouts   (then check the contact sheet)")
        else:
            fetch(client, args.limit, args.refresh, args.category)
    except StoreAskedUsToStop as exc:
        print(f"STOPPED: {exc}")
        return 2
    except KeyboardInterrupt:
        print("\nStopped by you. Run the same command again to continue where it stopped.")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
