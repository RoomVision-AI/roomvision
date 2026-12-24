"""Tests for the polite client and Vega discovery, against a fake local 'store'.
No real website is contacted. Run: python -m pytest -q   (from backend/)"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scraper import polite_http, vega
from scraper.polite_http import BlockedByRules, PoliteClient, StoreAskedUsToStop

PAGES = {}
HITS = []


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        HITS.append(self.path)
        status, body = PAGES.get(self.path, (404, b"not found"))
        self.send_response(status)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture()
def store(tmp_path, monkeypatch):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    PAGES.clear(); HITS.clear()
    PAGES["/robots.txt"] = (200, b"User-agent: *\nDisallow: /admin\nDisallow: /*?sort=\n")
    sm = "http://www.sitemaps.org/schemas/sitemap/0.9"
    PAGES["/sitemap.xml"] = (200, f'<sitemapindex xmlns="{sm}"><sitemap><loc>{base}/sitemap-categories.xml</loc></sitemap>'
                                  f'<sitemap><loc>{base}/sitemap-products-1.xml</loc></sitemap></sitemapindex>'.encode())
    PAGES["/sitemap-products-1.xml"] = (200, f'<urlset xmlns="{sm}">'
        f'<url><loc>{base}/en/furniture-interior/living-room-furniture/sofas/elisa.html</loc></url>'
        f'<url><loc>{base}/furniture-interior/living-room-furniture/sofas/elisa.html</loc></url>'
        f'<url><loc>{base}/en/kitchen/pans/pan-1.html</loc></url></urlset>'.encode())
    PAGES["/en/furniture-interior/living-room-furniture/sofas/elisa.html"] = (200, b"<html>Elisa</html>")
    monkeypatch.setattr(vega, "BASE_URL", base)
    monkeypatch.setattr(vega, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(vega, "URL_LIST", tmp_path / "sofa_urls.txt")
    client = PoliteClient(base, tmp_path, contact="team@example.com", delay_s=0)
    yield base, client
    srv.shutdown()


def test_needs_contact(tmp_path):
    with pytest.raises(ValueError):
        PoliteClient("http://x", tmp_path, contact="")


def test_rules(store):
    base, client = store
    with pytest.raises(BlockedByRules):
        client.get(base + "/admin/x.html", kind="pages")            # robots.txt
    with pytest.raises(BlockedByRules):
        client.get(base + "/en/sofas/?sort=price", kind="pages")    # query string
    with pytest.raises(BlockedByRules):
        client.get("https://other-site.example/x.html", kind="pages")  # other site
    assert "/admin/x.html" not in HITS


def test_user_agent_identifies_us(store):
    base, client = store
    assert "RoomVisionAI" in client.user_agent and "team@example.com" in client.user_agent


def test_discover_keeps_english_sofas_only(store):
    base, client = store
    urls = vega.discover(client)
    assert urls == [base + "/en/furniture-interior/living-room-furniture/sofas/elisa.html"]


def test_fetch_uses_cache_second_time(store, capsys):
    base, client = store
    vega.discover(client)
    vega.fetch(client, limit=5)
    page_hits = HITS.count("/en/furniture-interior/living-room-furniture/sofas/elisa.html")
    vega.fetch(client, limit=5)                       # second run: no new request
    assert HITS.count("/en/furniture-interior/living-room-furniture/sofas/elisa.html") == page_hits == 1
    assert "already saved" in capsys.readouterr().out


def test_stops_when_store_is_overloaded(store):
    base, client = store
    PAGES["/en/busy.html"] = (429, b"slow down")
    with pytest.raises(StoreAskedUsToStop):
        client.get(base + "/en/busy.html", kind="pages")


def test_categories_and_samples(store, capsys, monkeypatch, tmp_path):
    base, client = store
    sm = "http://www.sitemaps.org/schemas/sitemap/0.9"
    items = [f"{base}/furniture-interior/bedroom/beds/bed-{i}.html" for i in range(6)] + \
            [f"{base}/furniture-interior/living-room-furniture/sofas/s-{i}.html" for i in range(7)] + \
            [f"{base}/furniture-interior/kitchen/stools/stool-1.html", f"{base}/en/kitchen/pans/p.html"]
    PAGES["/sitemap-products-1.xml"] = (200, (f'<urlset xmlns="{sm}">' + "".join(
        f"<url><loc>{u}</loc></url>" for u in items) + "</urlset>").encode())
    PAGES["/furniture-interior/bedroom/beds/bed-0.html"] = (200, b"<html>bed</html>")
    monkeypatch.setattr(vega, "SAMPLE_DIR", tmp_path / "samples")
    vega.categories(client, sample=True)
    out = capsys.readouterr().out
    assert "7  /furniture-interior/living-room-furniture/sofas/" in out
    assert "6  /furniture-interior/bedroom/beds/" in out
    saved = sorted(p.name for p in (tmp_path / "samples").iterdir())
    assert saved == ["furniture-interior__bedroom__beds.html"]     # sofas skipped, stools too few
