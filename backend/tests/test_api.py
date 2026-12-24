"""The whole user journey through the API, on a throw-away database (needs TEST_DATABASE_URL,
like test_vega_import.py). Uses the 3 real Vega pages and a synthetic studio photo."""
import io
import json

import pytest
from PIL import Image

from tests.test_vega_import import DB_URL, engine, q, store_pages  # noqa: F401  (fixtures)

pytestmark = pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL not set")

CODES = "lilit=lilit-secret,jury=jury-secret"


@pytest.fixture()
def client(engine, store_pages, tmp_path, monkeypatch):
    import cv2
    from sqlalchemy import text
    from fastapi.testclient import TestClient
    from app import config, deps
    from render.cutouts import build_cutouts
    from scraper import vega
    from tests.test_render import studio_photo

    vega.import_pages(engine)
    imgdir = tmp_path / "raw" / "vega" / "images"
    imgdir.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(imgdir / "full.jpg"), studio_photo())
    with engine.begin() as conn:
        conn.execute(text("UPDATE product_images SET view_type = 'detail'"))
        conn.execute(text("""INSERT INTO product_images (product_id, source_url, position, view_type, storage_path)
                              SELECT id, 'test://f/' || id, 0, 'product_white_bg', 'raw/vega/images/full.jpg'
                              FROM products"""))
    build_cutouts(engine, tmp_path, "Vega")

    monkeypatch.setattr(config, "DATABASE_URL", DB_URL)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setenv("ACCESS_CODES", CODES)
    deps.engine.cache_clear()
    from app.main import app
    yield TestClient(app)
    deps.engine.cache_clear()


H = {"X-Access-Code": "lilit-secret"}
JURY = {"X-Access-Code": "jury-secret"}


def iphone_jpeg(w=1200, h=900, f35=26, portrait=False):
    im = Image.new("RGB", (w, h), (205, 195, 180))          # wall
    from PIL import ImageDraw
    d = ImageDraw.Draw(im)
    d.rectangle([0, h // 2, w, h], fill=(120, 95, 70))      # wooden floor, its own colour
    for x in range(0, w, 60):                               # floor boards
        d.line([x, h // 2, x, h], fill=(95, 75, 55), width=2)
    exif = Image.Exif()
    exif.get_ifd(0x8769)[0xA405] = f35
    if portrait:
        exif[0x0112] = 6
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def test_health_and_access(client):
    assert client.get("/api/health").json() == {"ok": True, "database": True}
    assert client.get("/api/products").status_code == 401
    assert client.get("/api/products", headers={"X-Access-Code": "wrong"}).status_code == 401
    assert client.get("/api/me", headers=H).json() == {"name": "lilit"}


def test_catalog_filters(client):
    all_ = client.get("/api/products", headers=H).json()
    assert len(all_) == 3 and all(p["placeable"] for p in all_)
    assert [p["price_amd"] for p in all_] == sorted(p["price_amd"] for p in all_)   # cheapest first
    p = all_[0]
    assert p["store"] == "Vega" and p["styles"] == ["modern"] and p["size_cm"]["width"] == 100
    assert len(client.get("/api/products?max_price=200000", headers=H).json()) == 1
    assert len(client.get("/api/products?max_width_cm=180", headers=H).json()) == 2
    assert len(client.get("/api/products?q=ALYASKA", headers=H).json()) == 1
    assert client.get(p["cutout_url"] + "?code=lilit-secret").headers["content-type"] == "image/png"


def test_full_journey(client, engine):
    from sqlalchemy import text
    proj = client.post("/api/projects", json={"name": "Living room", "budget_amd": 400000}, headers=H).json()

    # upload: portrait iPhone photo is turned upright and resized, lens read from EXIF
    up = client.post(f"/api/projects/{proj['id']}/photos", headers=H,
                     files={"file": ("room.jpg", iphone_jpeg(2000, 1500, portrait=True), "image/jpeg")})
    assert up.status_code == 201, up.text
    photo = up.json()
    assert (photo["width_px"], photo["height_px"]) == (1200, 1600)     # upright, max side 1600
    assert photo["calibration"]["focal_source"] == "exif" and photo["calibration"]["method"] == "default"
    assert client.get(photo["image_url"], headers=H).status_code == 200

    # mark a door: eye level 800; door 300 -> 1300 high, 2.0 m -> camera 1.0 m
    cal = client.put(f"/api/photos/{photo['id']}/calibration", headers=H,
                     json={"door_top_y": 300, "door_bottom_y": 1300, "door_confirmed": True}).json()
    assert cal["calibration"]["method"] == "reference_object"
    assert abs(cal["calibration"]["camera_height_m"] - 1.0) < 1e-3 and cal["calibration"]["confidence"] == 0.9
    bad = client.put(f"/api/photos/{photo['id']}/calibration", headers=H,
                     json={"door_top_y": 100, "door_bottom_y": 400})
    assert bad.status_code == 422

    sofa = client.get("/api/products?q=ALYASKA", headers=H).json()[0]
    # preview: a JPEG plus numbers; tapping above eye level is refused
    pv = client.post(f"/api/photos/{photo['id']}/preview", headers=H,
                     json={"product_id": sofa["id"], "x": 600, "y": 1400})
    assert pv.status_code == 200 and pv.headers["content-type"] == "image/jpeg"
    assert json.loads(pv.headers["x-render-info"])["distance_m"] > 0
    assert client.post(f"/api/photos/{photo['id']}/preview", headers=H,
                       json={"product_id": sofa["id"], "x": 600, "y": 500}).status_code == 422
    assert q(engine, "SELECT count(*) FROM renders")[0][0] == 0             # preview saves nothing

    # keep it: render saved, sofa lands on the checklist with today's price
    sv = client.post(f"/api/photos/{photo['id']}/renders", headers=H,
                     json={"product_id": sofa["id"], "x": 600, "y": 1400, "flip": True})
    assert sv.status_code == 201, sv.text
    assert client.get(sv.json()["image_url"], headers=H).status_code == 200
    cl = client.get(f"/api/projects/{proj['id']}/checklist", headers=H).json()
    assert len(cl["items"]) == 1 and cl["total_amd"] == 299_500 and cl["over_budget_amd"] == 0
    assert cl["items"][0]["price_changed"] is False

    # the store changes the price -> the checklist says so (F-23)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO product_prices (product_id, price_amd, observed_at) "
                          "VALUES (CAST(:p AS uuid), 279000, now() + interval '1 minute')"), {"p": sofa["id"]})
    item = client.get(f"/api/projects/{proj['id']}/checklist", headers=H).json()["items"][0]
    assert item["price_changed"] and (item["price_when_added_amd"], item["price_now_amd"]) == (299_500, 279_000)

    # bought it
    assert client.patch(f"/api/plan-items/{item['id']}", headers=H, json={"is_purchased": True}).status_code == 200
    assert client.get(f"/api/projects/{proj['id']}/checklist", headers=H).json()["still_to_buy_amd"] == 0

    # project overview
    full = client.get(f"/api/projects/{proj['id']}", headers=H).json()
    assert len(full["photos"]) == 1 and len(full["renders"]) == 1

    # someone else sees none of it
    assert client.get(f"/api/projects/{proj['id']}", headers=JURY).status_code == 404
    assert client.get(photo["image_url"], headers=JURY).status_code == 404
    assert client.get(sv.json()["image_url"] + "?code=jury-secret").status_code == 404
    assert client.patch(f"/api/plan-items/{item['id']}", headers=JURY, json={"is_purchased": False}).status_code == 404
    assert client.get("/api/projects", headers=JURY).json() == []

    # remove from plan, delete project
    assert client.delete(f"/api/plan-items/{item['id']}", headers=H).status_code == 204
    assert client.delete(f"/api/projects/{proj['id']}", headers=H).status_code == 204
    assert client.get("/api/projects", headers=H).json() == []


def test_not_a_photo_and_bad_ids(client):
    proj = client.post("/api/projects", json={"name": "x"}, headers=H).json()
    r = client.post(f"/api/projects/{proj['id']}/photos", headers=H,
                    files={"file": ("x.jpg", b"not an image", "image/jpeg")})
    assert r.status_code == 422
    assert client.get("/api/projects/not-a-uuid", headers=H).status_code == 404
    assert client.get("/api/products/00000000-0000-0000-0000-000000000000", headers=H).status_code == 404


def test_paint_walls_and_furnish_the_room(client, engine):
    import cv2
    import numpy as np
    proj = client.post("/api/projects", json={"name": "Paint test"}, headers=H).json()
    photo = client.post(f"/api/projects/{proj['id']}/photos", headers=H,
                        files={"file": ("room.jpg", iphone_jpeg(1200, 900), "image/jpeg")}).json()
    pid = photo["id"]

    def scene():
        r = client.get(f"/api/photos/{pid}/scene", headers=H)
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
        return cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)

    before = scene()
    # tap the plain upper half (the "wall"): it turns sage, the floor stays as it was
    r = client.post(f"/api/photos/{pid}/paint", headers=H, json={"x": 600, "y": 200, "color": "#B9C7B0", "color_name": "Sage"})
    assert r.status_code == 201, r.text
    assert r.json()["paint_layers"] == 1 and r.json()["area_share"] > 0.3
    after = scene()
    wall_before, wall_after = before[100:300, 300:900].mean(axis=(0, 1)), after[100:300, 300:900].mean(axis=(0, 1))
    assert np.abs(wall_after - wall_before).sum() > 20                       # the wall changed colour
    assert np.abs(after[700:880].astype(int) - before[700:880].astype(int)).mean() < 3   # the floor did not
    # a second tap, then undo twice, then clear
    client.post(f"/api/photos/{pid}/paint", headers=H, json={"x": 300, "y": 150, "color": "#e9c9bc"})
    assert client.delete(f"/api/photos/{pid}/paint/last", headers=H).json()["paint_layers"] == 1
    assert client.get(f"/api/projects/{proj['id']}", headers=H).json()["photos"][0]["paint_layers"] == 1
    assert client.delete(f"/api/photos/{pid}/paint", headers=H).json()["paint_layers"] == 0
    assert client.post(f"/api/photos/{pid}/paint", headers=H, json={"x": 1, "y": 1, "color": "red"}).status_code == 422

    # furnish: two sofas saved, both stay in the scene; removing one takes it out again
    sofas = client.get("/api/products", headers=H).json()
    assert all("photo_yaw_deg" in s for s in sofas)
    empty = scene()
    for sofa, x in [(sofas[0], 350), (sofas[1], 850)]:
        assert client.post(f"/api/photos/{pid}/renders", headers=H,
                           json={"product_id": sofa["id"], "x": x, "y": 820}).status_code == 201
    two = scene()
    left, right = (slice(600, 880), slice(150, 550)), (slice(600, 880), slice(650, 1050))
    assert np.abs(two[left].astype(int) - empty[left].astype(int)).mean() > 5
    assert np.abs(two[right].astype(int) - empty[right].astype(int)).mean() > 5
    # a third one previewed is drawn together with the two saved ones
    pv = client.post(f"/api/photos/{pid}/preview", headers=H, json={"product_id": sofas[2]["id"], "x": 600, "y": 870})
    img = cv2.imdecode(np.frombuffer(pv.content, np.uint8), cv2.IMREAD_COLOR)
    assert np.abs(img[left].astype(int) - empty[left].astype(int)).mean() > 5
    items = client.get(f"/api/projects/{proj['id']}/checklist", headers=H).json()["items"]
    client.delete(f"/api/plan-items/{items[0]['id']}", headers=H)
    one = scene()
    assert np.abs(one.astype(int) - two.astype(int)).mean() > 0.5               # one sofa left the photo

    # nobody else can paint or see this room
    assert client.post(f"/api/photos/{pid}/paint", headers=JURY, json={"x": 600, "y": 200, "color": "#000000"}).status_code == 404
    assert client.get(f"/api/photos/{pid}/scene?code=jury-secret").status_code == 404


def test_room_setup_choices_and_categories(client, engine):
    opts = client.get("/api/options", headers=H).json()
    assert {r["code"] for r in opts["room_types"]} >= {"living_room", "bedroom", "dining_room", "kids_room", "office"}
    assert [s["code"] for s in opts["styles"]] == ["modern", "minimalist", "scandinavian", "classic"]
    p = client.post("/api/projects", headers=H, json={"name": "Bedroom", "room_type": "bedroom", "style_code": "scandinavian",
                                                      "budget_amd": 900000, "length_cm": 420, "width_cm": 350}).json()
    full = client.get(f"/api/projects/{p['id']}", headers=H).json()
    assert full["room_type"] == "bedroom" and full["style_code"] == "scandinavian"
    assert full["room_size_cm"] == {"length": 420.0, "width": 350.0, "height": None}
    assert q(engine, "SELECT floor_size_source FROM rooms WHERE project_id = CAST(:p AS uuid)", p=p["id"])[0][0] == "user"
    assert client.get("/api/projects", headers=H).json()[0]["room_type"] == "bedroom"
    assert client.post("/api/projects", headers=H, json={"name": "x", "room_type": "garage"}).status_code == 422
    assert client.post("/api/projects", headers=H, json={"name": "x", "style_code": "gothic"}).status_code == 422
    cats = client.get("/api/categories?room_type=living_room", headers=H).json()
    assert cats[0]["slug"] == "sofa" and cats[0]["products"] == 3 and cats[0]["suits_room"]


def test_furnish_it_for_me(client, engine):
    from sqlalchemy import text
    # make one of the three test sofas an armchair, so the room has two categories to fill
    with engine.begin() as conn:
        conn.execute(text("""INSERT INTO categories (slug, name, kind) VALUES ('armchairs', 'Armchairs', 'furniture')
                             ON CONFLICT (slug) DO NOTHING"""))
        conn.execute(text("""UPDATE products SET category_id = (SELECT id FROM categories WHERE slug = 'armchairs')
                             WHERE id = (SELECT id FROM products ORDER BY external_id LIMIT 1)"""))
    p = client.post("/api/projects", headers=H, json={"name": "Living", "room_type": "living_room",
                                                      "budget_amd": 2_000_000}).json()
    ph = client.post(f"/api/projects/{p['id']}/photos", headers=H, files={"file": ("r.jpg", iphone_jpeg(), "image/jpeg")}).json()
    r = client.post(f"/api/photos/{ph['id']}/furnish", headers=H, json={})
    assert r.status_code == 200, r.text
    out = r.json()
    assert [x["category"] for x in out["pieces"]] == ["sofa", "armchairs"]      # main piece first
    assert out["set_amd"] <= 2_000_000 and out["total_amd"] == out["set_amd"]
    for piece in out["pieces"]:
        assert 0 < piece["x"] < 1200 and 450 < piece["y"] <= 900                  # on the floor, in the photo
    items = client.get(f"/api/projects/{p['id']}/checklist", headers=H).json()
    assert len(items["items"]) == 2
    assert client.get(f"/api/photos/{ph['id']}/scene", headers=H).status_code == 200

    # another set replaces the app's suggestion instead of adding to it
    client.post(f"/api/photos/{ph['id']}/furnish", headers=H, json={"round": 3})
    assert len(client.get(f"/api/projects/{p['id']}/checklist", headers=H).json()["items"]) == 2

    # someone else's photo is not found; a tiny budget gives a clear message
    assert client.post(f"/api/photos/{ph['id']}/furnish", headers=JURY, json={}).status_code == 404
    small = client.post("/api/projects", headers=H, json={"name": "Small", "room_type": "living_room", "budget_amd": 1000}).json()
    ph2 = client.post(f"/api/projects/{small['id']}/photos", headers=H, files={"file": ("r.jpg", iphone_jpeg(), "image/jpeg")}).json()
    r = client.post(f"/api/photos/{ph2['id']}/furnish", headers=H, json={})
    assert r.status_code == 422 and "budget" in r.json()["detail"]


def test_move_and_swap_a_piece_the_app_placed(client, engine):
    p = client.post("/api/projects", headers=H, json={"name": "Living", "room_type": "living_room", "budget_amd": 2_000_000}).json()
    ph = client.post(f"/api/projects/{p['id']}/photos", headers=H, files={"file": ("r.jpg", iphone_jpeg(), "image/jpeg")}).json()
    assert client.post(f"/api/photos/{ph['id']}/furnish", headers=H, json={}).status_code == 200
    pieces = client.get(f"/api/photos/{ph['id']}/pieces", headers=H).json()
    assert len(pieces) >= 1 and pieces[0]["product"]["size_cm"] and pieces[0]["item_id"]
    piece = pieces[0]

    # preview at a new spot, leaving the old copy out of the picture
    r = client.post(f"/api/photos/{ph['id']}/preview", headers=H,
                    json={"product_id": piece["product"]["id"], "x": 300, "y": 800, "flip": True, "exclude_item": piece["item_id"]})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"

    # swap for another sofa and move it: the list price follows the new product
    other = next(x for x in client.get("/api/products?category=sofa", headers=H).json() if x["id"] != piece["product"]["id"])
    r = client.put(f"/api/plan-items/{piece['item_id']}/placement", headers=H,
                   json={"product_id": other["id"], "x": 300, "y": 800, "flip": True})
    assert r.status_code == 200
    moved = {x["item_id"]: x for x in client.get(f"/api/photos/{ph['id']}/pieces", headers=H).json()}[piece["item_id"]]
    assert moved["product"]["id"] == other["id"] and (moved["x"], moved["y"], moved["flip"]) == (300, 800, True)
    lst = client.get(f"/api/projects/{p['id']}/checklist", headers=H).json()
    assert other["price_amd"] in [i["price_when_added_amd"] for i in lst["items"]]

    # a moved piece is the user's now: "another set" keeps it
    client.post(f"/api/photos/{ph['id']}/furnish", headers=H, json={"round": 1})
    assert piece["item_id"] in {x["item_id"] for x in client.get(f"/api/photos/{ph['id']}/pieces", headers=H).json()}

    # someone else can neither see nor move it
    assert client.get(f"/api/photos/{ph['id']}/pieces", headers=JURY).status_code == 404
    assert client.put(f"/api/plan-items/{piece['item_id']}/placement", headers=JURY,
                      json={"product_id": other["id"], "x": 1, "y": 800}).status_code == 404


def test_snap_a_piece_finds_similar_products(client, engine):
    from app import config
    import cv2
    from tests.test_render import studio_photo
    ok, jpg = cv2.imencode(".jpg", studio_photo())
    box = {"x0": "0.1", "y0": "0.2", "x1": "0.9", "y1": "0.85"}
    r = client.post("/api/similar", headers=H, data=box, files={"file": ("me.jpg", jpg.tobytes(), "image/jpeg")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["method"] == "colour" and body["results"]
    best = body["results"][0]
    assert best["placeable"] and 0 <= best["alike_percent"] <= 100 and best["product_url"]
    assert best["alike_percent"] >= 80                      # the catalogue's cutouts come from this very photo
    # the user's photo is not kept; the product vectors are cached for next time
    assert not (config.DATA_DIR / "uploads").exists() or not any((config.DATA_DIR / "uploads").iterdir())
    assert (config.DATA_DIR / "similar" / "colour.npz").exists()
    # a category narrows it; a tiny box is refused; a non-photo is refused; no code, no answer
    assert client.post("/api/similar", headers=H, data={**box, "category": "no-such"},
                       files={"file": ("me.jpg", jpg.tobytes(), "image/jpeg")}).json()["results"] == []
    assert client.post("/api/similar", headers=H, data={"x0": "0.5", "x1": "0.505"},
                       files={"file": ("me.jpg", jpg.tobytes(), "image/jpeg")}).status_code == 422
    assert client.post("/api/similar", headers=H, files={"file": ("x.jpg", b"hello", "image/jpeg")}).status_code == 422
    assert client.post("/api/similar", files={"file": ("me.jpg", jpg.tobytes(), "image/jpeg")}).status_code == 401


def test_furnish_uses_what_the_room_photo_shows(client, engine):
    """With room labels saved for the photo (what the model writes), the pieces go on the free
    floor only: here, the right half of the room; the left half is taken by furniture."""
    import cv2
    import numpy as np
    from app import config
    p = client.post("/api/projects", headers=H, json={"name": "Seen", "room_type": "living_room",
                                                      "budget_amd": 2_000_000}).json()
    ph = client.post(f"/api/projects/{p['id']}/photos", headers=H, files={"file": ("r.jpg", iphone_jpeg(), "image/jpeg")}).json()
    lab = np.zeros((900, 1200), np.uint8)              # wall
    lab[480:, 600:] = 3                                # free floor on the right
    lab[480:, :600] = 23                               # the room's own sofa fills the left
    (config.DATA_DIR / "seg").mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(config.DATA_DIR / "seg" / f"{ph['id']}.png"), lab)
    out = client.post(f"/api/photos/{ph['id']}/furnish", headers=H, json={}).json()
    assert out["pieces"]
    for piece in out["pieces"]:
        assert piece["x"] > 600 and piece["y"] > 480, piece          # on the free floor, not on the sofa
