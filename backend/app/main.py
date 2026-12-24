"""RoomVision AI API.

Run locally (from C:\\roomvision\\backend):   uvicorn app.main:app --reload
Docs (try every endpoint in the browser):    http://localhost:8000/docs

Every endpoint except /api/health needs the header  X-Access-Code: <your code>
(images can also take ?code=... because <img> tags cannot send headers).
"""
from __future__ import annotations

import io
import json
import os
import uuid
from datetime import datetime, timezone

import cv2
import numpy as np
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from app import config, storage_sync
from app.options import ROOM_CODES, ROOM_TYPES, STYLE_CODES, STYLES, room_relevance
from app.deps import User, current_user, engine
from render.calibration import calibrate, load_room_photo
from render.paint import wall_mask
from render.placement import RoomCamera
from render.scene import Piece, camera_of, compose
from render.service import NotPlaceable

app = FastAPI(title="RoomVision AI API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_credentials=False,
                   allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Render-Info"])

@app.on_event("startup")
def _fetch_files() -> None:
    """On a fresh server: copy cutouts, room photos and paint from the private Supabase bucket
    (if configured), then saved renders and, if RV_CLIP=on, the CLIP model in the background."""
    import logging
    import threading
    from app import storage_sync
    log = logging.getLogger("roomvision.storage")
    try:
        storage_sync.download(folders=["cutouts", "uploads", "paint"])
    except Exception as e:                     # the API still starts; placing furniture will say what is missing
        log.error("could not fetch files: %s", e)

    def later() -> None:
        try:
            storage_sync.download(folders=["renders/app"])
        except Exception as e:
            log.error("could not fetch renders: %s", e)
        if os.environ.get("RV_SEG", "on").lower() not in ("0", "off", "no", "false"):
            from render.roomseg import fetch_model as fetch_room_model
            try:
                fetch_room_model(config.DATA_DIR)
            except Exception as e:
                log.error("could not fetch the room model (Furnish places from the camera alone): %s", e)
        if os.environ.get("RV_CLIP", "").lower() in ("1", "on", "yes", "true"):
            from app.similar import fetch_model
            try:
                fetch_model(config.DATA_DIR)
            except Exception as e:
                log.error("could not fetch the CLIP model (Snap matches by colour and shape): %s", e)
    threading.Thread(target=later, daemon=True).start()


STALE_PRICE_DAYS = 7     # F-24: prices older than this get a "confirm in store" warning


# ----------------------------------------------------------------------------- helpers

def media_user(request: Request, code: str | None = Query(default=None)) -> User:
    """Like current_user, but also accepts ?code= (for <img src=...>)."""
    return current_user(request.headers.get("x-access-code") or code or "")


def _price_info(observed_at, price, regular, promo_until) -> dict:
    now = datetime.now(timezone.utc)
    age_days = (now - observed_at).days if observed_at else None
    promo_over = bool(promo_until and promo_until < now.date())
    return {
        "price_amd": regular if (promo_over and regular) else price,   # F-25: promo ended
        "regular_price_amd": regular, "promo_until": promo_until.isoformat() if promo_until else None,
        "price_checked_at": observed_at.isoformat() if observed_at else None,
        "price_is_stale": age_days is not None and age_days > STALE_PRICE_DAYS,
    }


def _own_photo(conn, photo_id: str, user: User):
    r = conn.execute(text("""
        SELECT ph.*, r.project_id FROM room_photos ph
        JOIN rooms r ON r.id = ph.room_id JOIN projects p ON p.id = r.project_id
        WHERE ph.id = CAST(:id AS uuid) AND p.owner_id = :u"""), {"id": photo_id, "u": user.id}).mappings().first()
    if r is None:
        raise HTTPException(404, "photo not found")
    return r


def _own_project(conn, project_id: str, user: User):
    r = conn.execute(text("SELECT * FROM projects WHERE id = CAST(:id AS uuid) AND owner_id = :u"),
                     {"id": project_id, "u": user.id}).mappings().first()
    if r is None:
        raise HTTPException(404, "project not found")
    return r


def _camera(photo) -> RoomCamera:
    return RoomCamera(float(photo["horizon_y"]), float(photo["camera_height_m"]), float(photo["focal_px"]))


def _photo_json(p, paint_layers: int = 0) -> dict:
    return {"id": str(p["id"]), "width_px": p["width_px"], "height_px": p["height_px"],
            "image_url": f"/api/photos/{p['id']}/image", "scene_url": f"/api/photos/{p['id']}/scene",
            "paint_layers": paint_layers,
            "calibration": {"horizon_y": float(p["horizon_y"]), "camera_height_m": float(p["camera_height_m"]),
                            "focal_px": float(p["focal_px"]), "focal_source": p["focal_source"],
                            "method": p["calibration_method"], "reference_object": p["reference_object"],
                            "confidence": float(p["calibration_confidence"])}}


def _valid_id(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise HTTPException(404, "not found")


# ----------------------------------------------------------------------------- health / me

@app.get("/api/health")
def health():
    try:
        with engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"ok": True, "database": True}
    except Exception:
        return {"ok": False, "database": False}


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return {"name": user.name}


@app.get("/api/options")
def options(user: User = Depends(current_user)):
    """The choices offered when setting up a room."""
    return {"room_types": ROOM_TYPES, "styles": STYLES}


@app.get("/api/categories")
def categories(user: User = Depends(current_user), room_type: str | None = None):
    """Furniture categories that have something to place, the ones that suit the room first."""
    with engine().connect() as conn:
        rows = conn.execute(text("""
            SELECT c.slug, c.name, count(DISTINCT p.id) AS n
            FROM categories c JOIN products p ON p.category_id = c.id AND p.is_active AND p.width_cm IS NOT NULL
            JOIN product_images i ON i.product_id = p.id AND i.cutout_path IS NOT NULL
            WHERE c.kind = 'furniture' GROUP BY c.slug, c.name""")).all()
    cats = [{"slug": s, "name": n, "products": c, "suits_room": room_relevance(room_type, s) < 100} for s, n, c in rows]
    cats.sort(key=lambda c: (room_relevance(room_type, c["slug"]), -c["products"]))
    return cats


# ----------------------------------------------------------------------------- catalog

PRODUCT_SQL = """
    SELECT p.id, p.external_id, p.name, p.brand, p.product_url, p.availability,
           p.width_cm, p.depth_cm, p.height_cm, p.dimensions_source,
           r.name AS store, c.slug AS category,
           cp.price_amd, cp.regular_price_amd, cp.promo_until, cp.observed_at,
           img.cutout_path, img.camera_yaw_deg,
           COALESCE((SELECT array_agg(DISTINCT s.style_code) FROM product_styles s
                     WHERE s.product_id = p.id), '{}') AS styles
    FROM products p
    JOIN retailers r ON r.id = p.retailer_id
    JOIN categories c ON c.id = p.category_id
    LEFT JOIN product_current_price cp ON cp.product_id = p.id
    LEFT JOIN LATERAL (SELECT cutout_path, camera_yaw_deg FROM product_images i
                       WHERE i.product_id = p.id AND i.cutout_path IS NOT NULL LIMIT 1) img ON true
"""


def _product_json(r) -> dict:
    dims = [r["width_cm"], r["depth_cm"], r["height_cm"]]
    return {
        "id": str(r["id"]), "external_id": r["external_id"], "name": r["name"], "brand": r["brand"],
        "store": r["store"], "category": r["category"], "product_url": r["product_url"],
        "availability": r["availability"], "styles": list(r["styles"] or []),
        "size_cm": None if None in dims else {"width": float(dims[0]), "depth": float(dims[1]), "height": float(dims[2])},
        "size_is_estimate": r["dimensions_source"] not in (None, "spec_table", "manual"),
        "cutout_url": f"/api/products/{r['id']}/cutout" if r["cutout_path"] else None,
        "placeable": r["cutout_path"] is not None and None not in dims,
        "photo_yaw_deg": float(r["camera_yaw_deg"]) if r["camera_yaw_deg"] is not None else 20.0,
        **_price_info(r["observed_at"], r["price_amd"], r["regular_price_amd"], r["promo_until"]),
    }


@app.get("/api/products")
def list_products(user: User = Depends(current_user), q: str | None = None, category: str = "sofa",
                  max_price: int | None = None, max_width_cm: float | None = None,
                  style: str | None = None, placeable_only: bool = True,
                  limit: int = Query(60, le=200), offset: int = 0):
    sql = PRODUCT_SQL + """
        WHERE p.is_active AND c.slug = :cat
          AND (CAST(:q AS text) IS NULL OR p.name ILIKE '%' || :q || '%')
          AND (CAST(:maxp AS integer) IS NULL OR cp.price_amd <= :maxp)
          AND (CAST(:maxw AS numeric) IS NULL OR p.width_cm <= :maxw)
          AND (CAST(:style AS text) IS NULL OR EXISTS (SELECT 1 FROM product_styles s
                                                        WHERE s.product_id = p.id AND s.style_code = :style))
          AND (NOT :placeable OR (img.cutout_path IS NOT NULL AND p.width_cm IS NOT NULL))
        ORDER BY cp.price_amd NULLS LAST, p.name
        LIMIT :lim OFFSET :off"""
    with engine().connect() as conn:
        rows = conn.execute(text(sql), {"cat": category, "q": q, "maxp": max_price, "maxw": max_width_cm,
                                        "style": style, "placeable": placeable_only,
                                        "lim": limit, "off": offset}).mappings().all()
    return [_product_json(r) for r in rows]


@app.get("/api/products/{product_id}")
def get_product(product_id: str, user: User = Depends(current_user)):
    with engine().connect() as conn:
        r = conn.execute(text(PRODUCT_SQL + " WHERE p.id = CAST(:id AS uuid)"),
                         {"id": _valid_id(product_id)}).mappings().first()
    if r is None:
        raise HTTPException(404, "product not found")
    return _product_json(r)


@app.get("/api/products/{product_id}/cutout")
def product_cutout(product_id: str, user: User = Depends(media_user)):
    with engine().connect() as conn:
        path = conn.execute(text("SELECT cutout_path FROM product_images WHERE product_id = CAST(:id AS uuid) "
                                 "AND cutout_path IS NOT NULL LIMIT 1"), {"id": _valid_id(product_id)}).scalar()
    if not path or not storage_sync.ensure(path).exists():
        raise HTTPException(404, "no cutout")
    return FileResponse(config.DATA_DIR / path, media_type="image/png",
                        headers={"Cache-Control": "private, max-age=86400"})


# ----------------------------------------------------------------------------- projects

class NewProject(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    budget_amd: int | None = Field(default=None, gt=0)
    style_code: str | None = None
    room_type: str = "living_room"
    length_cm: float | None = Field(default=None, gt=50, lt=5000)    # the room, if the user knows it
    width_cm: float | None = Field(default=None, gt=50, lt=5000)
    height_cm: float | None = Field(default=None, gt=150, lt=800)


@app.post("/api/projects", status_code=201)
def create_project(body: NewProject, user: User = Depends(current_user)):
    if body.room_type not in ROOM_CODES:
        raise HTTPException(422, "unknown room type")
    if body.style_code is not None and body.style_code not in STYLE_CODES:
        raise HTTPException(422, "unknown style")
    floor_known = body.length_cm is not None and body.width_cm is not None
    with engine().begin() as conn:
        pid = conn.execute(text("""
            INSERT INTO projects (owner_id, name, budget_amd, style_code) VALUES (:u, :n, :b, :s)
            RETURNING id"""), {"u": user.id, "n": body.name, "b": body.budget_amd, "s": body.style_code}).scalar_one()
        conn.execute(text("""
            INSERT INTO rooms (project_id, room_type, length_cm, width_cm, height_cm, floor_size_source, height_source)
            VALUES (:p, :t, :l, :w, :h, :fs, :hs)"""),             # one room per project for now
            {"p": pid, "t": body.room_type, "l": body.length_cm, "w": body.width_cm, "h": body.height_cm,
             "fs": "user" if floor_known else None, "hs": "user" if body.height_cm else None})
    return {"id": str(pid), "name": body.name, "budget_amd": body.budget_amd, "style_code": body.style_code,
            "room_type": body.room_type}


@app.get("/api/projects")
def list_projects(user: User = Depends(current_user)):
    with engine().connect() as conn:
        rows = conn.execute(text("""
            SELECT p.id, p.name, p.budget_amd, p.style_code, p.created_at,
                   (SELECT r.room_type FROM rooms r WHERE r.project_id = p.id ORDER BY r.created_at LIMIT 1) AS room_type,
                   (SELECT count(*) FROM room_photos ph JOIN rooms r ON r.id = ph.room_id
                    WHERE r.project_id = p.id) AS photos,
                   (SELECT ph.id FROM room_photos ph JOIN rooms r ON r.id = ph.room_id
                    WHERE r.project_id = p.id ORDER BY ph.created_at DESC LIMIT 1) AS last_photo
            FROM projects p WHERE p.owner_id = :u ORDER BY p.created_at DESC"""), {"u": user.id}).mappings().all()
    return [{"id": str(r["id"]), "name": r["name"], "budget_amd": r["budget_amd"], "style_code": r["style_code"],
             "room_type": r["room_type"],
             "photos": r["photos"], "cover_url": f"/api/photos/{r['last_photo']}/image" if r["last_photo"] else None}
            for r in rows]


@app.get("/api/projects/{project_id}")
def get_project(project_id: str, user: User = Depends(current_user)):
    with engine().connect() as conn:
        p = _own_project(conn, _valid_id(project_id), user)
        room = conn.execute(text("SELECT room_type, length_cm, width_cm, height_cm FROM rooms WHERE project_id = :p "
                                 "ORDER BY created_at LIMIT 1"), {"p": p["id"]}).mappings().first()
        photos = conn.execute(text("""
            SELECT ph.* FROM room_photos ph JOIN rooms r ON r.id = ph.room_id
            WHERE r.project_id = :p ORDER BY ph.created_at"""), {"p": p["id"]}).mappings().all()
        renders = conn.execute(text("""
            SELECT re.id, re.room_photo_id, re.created_at FROM renders re JOIN plans pl ON pl.id = re.plan_id
            WHERE pl.project_id = :p ORDER BY re.created_at DESC"""), {"p": p["id"]}).mappings().all()
        paints = {str(k): v for k, v in conn.execute(text("""
            SELECT pl.room_photo_id, count(*) FROM paint_layers pl JOIN room_photos ph ON ph.id = pl.room_photo_id
            JOIN rooms r ON r.id = ph.room_id WHERE r.project_id = :p GROUP BY 1"""), {"p": p["id"]}).all()}
    return {"id": str(p["id"]), "name": p["name"], "budget_amd": p["budget_amd"], "style_code": p["style_code"],
            "room_type": room["room_type"] if room else None,
            "room_size_cm": ({"length": float(room["length_cm"]), "width": float(room["width_cm"]),
                              "height": float(room["height_cm"]) if room["height_cm"] else None}
                             if room and room["length_cm"] and room["width_cm"] else None),
            "photos": [_photo_json(ph, paints.get(str(ph["id"]), 0)) for ph in photos],
            "renders": [{"id": str(r["id"]), "photo_id": str(r["room_photo_id"]),
                         "image_url": f"/api/renders/{r['id']}/image"} for r in renders]}


@app.delete("/api/projects/{project_id}", status_code=204)
def delete_project(project_id: str, user: User = Depends(current_user)):
    with engine().begin() as conn:
        _own_project(conn, _valid_id(project_id), user)
        conn.execute(text("DELETE FROM projects WHERE id = CAST(:id AS uuid)"), {"id": project_id})


# ----------------------------------------------------------------------------- room photos

@app.post("/api/projects/{project_id}/photos", status_code=201)
async def upload_photo(project_id: str, file: UploadFile = File(...), user: User = Depends(current_user)):
    data = await file.read()
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"photo larger than {config.MAX_UPLOAD_MB} MB")
    try:
        photo = load_room_photo(io.BytesIO(data))
    except Exception:
        raise HTTPException(422, "this file is not a photo we can read (use JPEG or PNG)")
    h, w = photo.bgr.shape[:2]
    s = config.MAX_PHOTO_SIDE / max(h, w)
    if s < 1:
        photo.bgr = cv2.resize(photo.bgr, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    h, w = photo.bgr.shape[:2]
    cal = calibrate(photo)                       # defaults until the user marks a door
    with engine().begin() as conn:
        p = _own_project(conn, _valid_id(project_id), user)
        room_id = conn.execute(text("SELECT id FROM rooms WHERE project_id = :p ORDER BY created_at LIMIT 1"),
                               {"p": p["id"]}).scalar()
        photo_id = uuid.uuid4()
        rel = f"uploads/{photo_id}.jpg"
        (config.DATA_DIR / "uploads").mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(config.DATA_DIR / rel), photo.bgr, [cv2.IMWRITE_JPEG_QUALITY, 90])
        storage_sync.keep(rel)
        f = cal.as_db_fields()
        row = conn.execute(text("""
            INSERT INTO room_photos (id, room_id, storage_path, width_px, height_px, horizon_y, camera_height_m,
                                     focal_px, focal_source, calibration_method, reference_object, calibration_confidence)
            VALUES (:id, :room, :path, :w, :h, :hy, :ch, :f, :fs, :cm, CAST(:ref AS jsonb), :conf)
            RETURNING *"""), {"id": photo_id, "room": room_id, "path": rel, "w": w, "h": h,
                               "hy": f["horizon_y"], "ch": f["camera_height_m"], "f": f["focal_px"],
                               "fs": f["focal_source"], "cm": f["calibration_method"],
                               "ref": json.dumps(f["reference_object"]), "conf": f["calibration_confidence"]}).mappings().first()
    return {**_photo_json(row), "notes": cal.notes}


@app.post("/api/similar")
async def similar(file: UploadFile = File(...), x0: float = Form(0.0), y0: float = Form(0.0),
                  x1: float = Form(1.0), y1: float = Form(1.0), category: str | None = Form(None),
                  user: User = Depends(current_user)):
    """Snap a piece you like: the most similar real products. The box (fractions of the photo)
    says which piece; the photo is compared in memory and never saved."""
    from app.similar import matcher, shown_percent
    data = await file.read()
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"photo larger than {config.MAX_UPLOAD_MB} MB")
    try:
        bgr = load_room_photo(io.BytesIO(data)).bgr          # EXIF rotation applied
    except Exception:
        raise HTTPException(422, "this file is not a photo we can read (use JPEG or PNG)")
    h, w = bgr.shape[:2]
    bx0, bx1 = sorted((min(max(x0, 0.0), 1.0), min(max(x1, 0.0), 1.0)))
    by0, by1 = sorted((min(max(y0, 0.0), 1.0), min(max(y1, 0.0), 1.0)))
    crop = bgr[round(by0 * h):round(by1 * h), round(bx0 * w):round(bx1 * w)]
    if crop.shape[0] < 16 or crop.shape[1] < 16:
        raise HTTPException(422, "draw a bigger box around the piece")
    with engine().connect() as conn:
        method, top = matcher(config.DATA_DIR).find(conn, crop, category or None)
        if not top:
            return {"method": method, "results": []}
        rows = conn.execute(text(PRODUCT_SQL + " WHERE p.id = ANY(CAST(:ids AS uuid[]))"),
                            {"ids": [i for i, _ in top]}).mappings().all()
    by_id = {str(r["id"]): r for r in rows}
    return {"method": method,
            "results": [{**_product_json(by_id[i]), "alike_percent": shown_percent(s, method)}
                        for i, s in top if i in by_id]}


@app.get("/api/photos/{photo_id}/image")
def photo_image(photo_id: str, user: User = Depends(media_user)):
    with engine().connect() as conn:
        ph = _own_photo(conn, _valid_id(photo_id), user)
    path = storage_sync.ensure(ph["storage_path"])
    if not path.exists():
        raise HTTPException(404, "this room's photo is missing: add the photo again")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


class DoorMarks(BaseModel):
    door_top_y: float
    door_bottom_y: float
    door_height_cm: float = Field(200, ge=150, le=300)
    door_confirmed: bool = False
    horizon_y: float | None = None


@app.put("/api/photos/{photo_id}/calibration")
def set_calibration(photo_id: str, body: DoorMarks, user: User = Depends(current_user)):
    with engine().begin() as conn:
        ph = _own_photo(conn, _valid_id(photo_id), user)
        img = cv2.imread(str(storage_sync.ensure(ph["storage_path"])))
        from render.calibration import RoomPhoto
        f35 = float(ph["focal_px"]) * 36.0 / max(ph["width_px"], ph["height_px"]) if ph["focal_source"] == "exif" else None
        try:
            cal = calibrate(RoomPhoto(img, f35), door=(body.door_top_y, body.door_bottom_y),
                            door_height_m=body.door_height_cm / 100, door_confirmed=body.door_confirmed,
                            horizon_y=body.horizon_y)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        f = cal.as_db_fields()
        row = conn.execute(text("""
            UPDATE room_photos SET horizon_y = :hy, camera_height_m = :ch, focal_px = :f, focal_source = :fs,
                   calibration_method = :cm, reference_object = CAST(:ref AS jsonb), calibration_confidence = :conf
            WHERE id = :id RETURNING *"""), {"hy": f["horizon_y"], "ch": f["camera_height_m"], "f": f["focal_px"],
                                             "fs": f["focal_source"], "cm": f["calibration_method"],
                                             "ref": json.dumps(f["reference_object"]),
                                             "conf": f["calibration_confidence"], "id": ph["id"]}).mappings().first()
    return {**_photo_json(row), "notes": cal.notes}


# ----------------------------------------------------------------------------- placing furniture

class Placement(BaseModel):
    product_id: str
    x: float
    y: float
    flip: bool = False
    exclude_item: str | None = None     # when moving or swapping a saved piece: leave the old one out


def _render(conn, ph, body: Placement):
    """The scene (paint + saved furniture) with the new piece drawn in."""
    try:
        piece = Piece(_valid_id(body.product_id), body.x, body.y, body.flip)
        from render.service import load_catalog_product
        item = load_catalog_product(conn, config.DATA_DIR, product_id=piece.product_id)
        exclude = _valid_id(body.exclude_item) if body.exclude_item else None
        out, info = compose(conn, config.DATA_DIR, ph, extra=piece, exclude_item=exclude)
    except LookupError:
        raise HTTPException(404, "product not found")
    except (NotPlaceable, ValueError) as exc:
        raise HTTPException(422, str(exc))
    return item, out, info


def _jpeg(img, quality=85) -> bytes:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buf.tobytes()


@app.get("/api/photos/{photo_id}/scene")
def scene(photo_id: str, user: User = Depends(media_user), furniture: bool = True):
    """The room as it is in the plan right now: painted walls and saved furniture."""
    with engine().connect() as conn:
        ph = _own_photo(conn, _valid_id(photo_id), user)
        img, _ = compose(conn, config.DATA_DIR, ph, with_furniture=furniture)
    return Response(_jpeg(img), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


class PaintTap(BaseModel):
    x: float
    y: float
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    color_name: str | None = Field(default=None, max_length=60)


@app.post("/api/photos/{photo_id}/paint", status_code=201)
def paint(photo_id: str, body: PaintTap, user: User = Depends(current_user)):
    """Find the wall around the tapped point and paint it (one tap = one layer)."""
    with engine().begin() as conn:
        ph = _own_photo(conn, _valid_id(photo_id), user)
        img = cv2.imread(str(storage_sync.ensure(ph["storage_path"])))
        mask = wall_mask(img, body.x, body.y)
        if not mask.any():
            raise HTTPException(422, "That spot does not look like a wall. Tap an open area of wall.")
        layer_id = uuid.uuid4()
        rel = f"paint/{layer_id}.png"
        (config.DATA_DIR / "paint").mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(config.DATA_DIR / rel), mask)
        storage_sync.keep(rel)
        conn.execute(text("""INSERT INTO paint_layers (id, room_photo_id, mask_path, color_hex, color_name)
                             VALUES (:id, :p, :m, :c, :n)"""),
                     {"id": layer_id, "p": ph["id"], "m": rel, "c": body.color.lower(), "n": body.color_name})
        count = conn.execute(text("SELECT count(*) FROM paint_layers WHERE room_photo_id = :p"), {"p": ph["id"]}).scalar_one()
    return {"layer_id": str(layer_id), "paint_layers": count, "area_share": round(float((mask > 127).mean()), 3)}


@app.delete("/api/photos/{photo_id}/paint/last")
def undo_paint(photo_id: str, user: User = Depends(current_user)):
    with engine().begin() as conn:
        ph = _own_photo(conn, _valid_id(photo_id), user)
        conn.execute(text("""DELETE FROM paint_layers WHERE id = (SELECT id FROM paint_layers
                             WHERE room_photo_id = :p ORDER BY created_at DESC LIMIT 1)"""), {"p": ph["id"]})
        count = conn.execute(text("SELECT count(*) FROM paint_layers WHERE room_photo_id = :p"), {"p": ph["id"]}).scalar_one()
    return {"paint_layers": count}


@app.delete("/api/photos/{photo_id}/paint")
def clear_paint(photo_id: str, user: User = Depends(current_user)):
    with engine().begin() as conn:
        ph = _own_photo(conn, _valid_id(photo_id), user)
        conn.execute(text("DELETE FROM paint_layers WHERE room_photo_id = :p"), {"p": ph["id"]})
    return {"paint_layers": 0}


@app.post("/api/photos/{photo_id}/preview")
def preview(photo_id: str, body: Placement, user: User = Depends(current_user)):
    """Try a product at a spot. Returns the picture (JPEG); nothing is saved."""
    with engine().connect() as conn:
        ph = _own_photo(conn, _valid_id(photo_id), user)
        item, out, info = _render(conn, ph, body)
    info.update(confidence=float(ph["calibration_confidence"]), method=ph["calibration_method"])
    return Response(_jpeg(out), media_type="image/jpeg", headers={"X-Render-Info": json.dumps(info)})


@app.post("/api/photos/{photo_id}/renders", status_code=201)
def save_render(photo_id: str, body: Placement, user: User = Depends(current_user)):
    """Keep this placement: saves the picture and adds the product to the room's plan
    (which is also the shopping checklist), with the price seen right now."""
    with engine().begin() as conn:
        ph = _own_photo(conn, _valid_id(photo_id), user)
        item, out, info = _render(conn, ph, body)
        if not item.price_id:
            raise HTTPException(422, "this product has no price")
        proj = conn.execute(text("SELECT budget_amd FROM projects WHERE id = :p"), {"p": ph["project_id"]}).mappings().first()
        plan_id = conn.execute(text("""
            INSERT INTO plans (project_id, room_id, version, created_by, budget_amd)
            VALUES (:p, :r, 1, 'user', :b)
            ON CONFLICT (room_id, version) DO UPDATE SET budget_amd = EXCLUDED.budget_amd
            RETURNING id"""), {"p": ph["project_id"], "r": ph["room_id"], "b": proj["budget_amd"]}).scalar_one()
        item_id = conn.execute(text("""
            INSERT INTO plan_items (plan_id, product_id, price_id, target, quantity, unit_price_amd,
                                    line_total_amd, placement, reason)
            VALUES (:plan, :prod, :price, 'furniture', 1, :up, :up, CAST(:pl AS jsonb), 'placed by the user')
            RETURNING id"""), {"plan": plan_id, "prod": item.id, "price": item.price_id, "up": item.price_amd,
                               "pl": json.dumps({"x": body.x, "y": body.y, "flip": body.flip,
                                                 "photo_id": str(ph["id"])})}).scalar_one()
        conn.execute(text("UPDATE plans SET total_amd = (SELECT COALESCE(sum(line_total_amd), 0) FROM plan_items "
                          "WHERE plan_id = :p) WHERE id = :p"), {"p": plan_id})
        render_id = uuid.uuid4()
        rel = f"renders/app/{render_id}.jpg"
        (config.DATA_DIR / "renders" / "app").mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(config.DATA_DIR / rel), out, [cv2.IMWRITE_JPEG_QUALITY, 90])
        storage_sync.keep(rel)
        conn.execute(text("INSERT INTO renders (id, plan_id, room_photo_id, track, storage_path) "
                          "VALUES (:id, :plan, :ph, 'A', :path)"),
                     {"id": render_id, "plan": plan_id, "ph": ph["id"], "path": rel})
    return {"render_id": str(render_id), "image_url": f"/api/renders/{render_id}/image",
            "plan_item_id": str(item_id), **info}


# ----------------------------------------------------------------------------- furnish it for me

APP_REASON = "chosen by the app"


class FurnishRequest(BaseModel):
    round: int = Field(0, ge=0, le=1000)     # 0 = the best set; 1, 2, ... = other good sets ("Try another set")
    avoid: list[str] = Field(default_factory=list, max_length=500)   # products already suggested in this room


def _room_labels(ph):
    """What the room photo shows, pixel by pixel (floor, wall, furniture...), computed once per photo
    and kept next to it (data/seg/<photo id>.png, also in the bucket). None without the model."""
    from render.roomseg import segmenter
    rel = f"seg/{ph['id']}.png"
    path = storage_sync.ensure(rel)
    w, h = int(ph["width_px"]), int(ph["height_px"])
    if path.exists():
        lab = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if lab is not None:
            return cv2.resize(lab, (w, h), interpolation=cv2.INTER_NEAREST)
    seg = segmenter(config.DATA_DIR)
    if seg is None:
        return None
    img = cv2.imread(str(storage_sync.ensure(ph["storage_path"])))
    if img is None:
        return None
    try:
        lab = seg.labels(img)
    except Exception as e:
        print(f"[roomseg] could not label photo {ph['id']}: {e}")
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), lab)
    storage_sync.keep(rel)
    return cv2.resize(lab, (w, h), interpolation=cv2.INTER_NEAREST)


@app.post("/api/photos/{photo_id}/furnish")
def furnish(photo_id: str, body: FurnishRequest, user: User = Depends(current_user)):
    """One tap: choose a set for this room (type, style, budget left) and place it in the photo.
    Pieces the user placed stay; the app's previous suggestion is replaced."""
    from app import planner
    with engine().begin() as conn:
        ph = _own_photo(conn, _valid_id(photo_id), user)
        room = conn.execute(text("""
            SELECT r.room_type, r.length_cm, r.width_cm, p.style_code, p.budget_amd
            FROM rooms r JOIN projects p ON p.id = r.project_id WHERE r.id = :r"""),
            {"r": ph["room_id"]}).mappings().first()
        plan_id = conn.execute(text("""
            INSERT INTO plans (project_id, room_id, version, created_by, budget_amd)
            VALUES (:p, :r, 1, 'user', :b)
            ON CONFLICT (room_id, version) DO UPDATE SET budget_amd = EXCLUDED.budget_amd
            RETURNING id"""), {"p": ph["project_id"], "r": ph["room_id"], "b": room["budget_amd"]}).scalar_one()
        previous = conn.execute(text(
            "DELETE FROM plan_items WHERE plan_id = :p AND reason = :why AND NOT is_purchased RETURNING product_id"),
            {"p": plan_id, "why": APP_REASON}).scalars().all()
        avoid = frozenset([str(x) for x in previous] + body.avoid) if body.round else frozenset()
        kept = conn.execute(text("""
            SELECT c.slug, COALESCE(sum(pi.line_total_amd), 0) AS spent
            FROM plan_items pi JOIN products pr ON pr.id = pi.product_id JOIN categories c ON c.id = pr.category_id
            WHERE pi.plan_id = :p GROUP BY c.slug"""), {"p": plan_id}).all()
        have = {slug for slug, _ in kept}
        spent = sum(int(v) for _, v in kept)
        budget_left = None if room["budget_amd"] is None else int(room["budget_amd"]) - spent

        rows = conn.execute(text(PRODUCT_SQL + """
            WHERE p.is_active AND c.kind = 'furniture' AND img.cutout_path IS NOT NULL
              AND p.width_cm IS NOT NULL AND p.depth_cm IS NOT NULL AND p.height_cm IS NOT NULL
              AND cp.price_amd IS NOT NULL""")).mappings().all()
        long_wall = max(room["length_cm"] or 0, room["width_cm"] or 0) or None
        by_cat: dict[str, list] = {}
        for r in rows:
            c = planner.Candidate(str(r["id"]), r["name"], r["category"], int(r["price_amd"]),
                                  float(r["width_cm"]) / 100, float(r["depth_cm"]) / 100, float(r["height_cm"]) / 100,
                                  float(r["camera_yaw_deg"]) if r["camera_yaw_deg"] is not None else 20.0,
                                  tuple(r["styles"] or ()))
            if planner.fits_room(c, float(long_wall) if long_wall else None) and planner.plausible(c):
                by_cat.setdefault(r["category"], []).append(c)
        order = sorted((s for s in by_cat if s not in have and room_relevance(room["room_type"], s) < 100),
                       key=lambda s: (room_relevance(room["room_type"], s), -len(by_cat[s])))
        if not order:
            raise HTTPException(422, "nothing left to add for this room: every suitable category is already in it")
        picks = planner.choose([by_cat[s] for s in order], budget_left, room["style_code"], body.round, avoid)
        if not picks:
            raise HTTPException(422, "nothing fits in the budget that is left")
        labels = _room_labels(ph)
        from render.roomseg import free_floor, furniture as furniture_mask
        spots = planner.layout(camera_of(ph), int(ph["width_px"]), int(ph["height_px"]), picks, variant=body.round,
                               free=None if labels is None else free_floor(labels),
                               furniture=None if labels is None else furniture_mask(labels))
        placed = []
        for pick, x, y, flip in spots:
            c = pick.candidate
            price_id = conn.execute(text("SELECT price_id FROM product_current_price WHERE product_id = :p"),
                                    {"p": c.product_id}).scalar_one()
            conn.execute(text("""
                INSERT INTO plan_items (plan_id, product_id, price_id, target, quantity, unit_price_amd,
                                        line_total_amd, placement, reason)
                VALUES (:plan, :prod, :price, 'furniture', 1, :up, :up, CAST(:pl AS jsonb), :why)"""),
                {"plan": plan_id, "prod": c.product_id, "price": price_id, "up": c.price_amd, "why": APP_REASON,
                 "pl": json.dumps({"x": x, "y": y, "flip": flip, "photo_id": str(ph["id"])})})
            placed.append({"product_id": c.product_id, "name": c.name, "category": c.category,
                           "price_amd": c.price_amd, "width_cm": round(c.width_m * 100), "x": x, "y": y})
        total = conn.execute(text("""UPDATE plans SET total_amd = (SELECT COALESCE(sum(line_total_amd), 0)
                                     FROM plan_items WHERE plan_id = :p) WHERE id = :p RETURNING total_amd"""),
                             {"p": plan_id}).scalar_one()
    return {"pieces": placed, "set_amd": sum(p["price_amd"] for p in placed), "total_amd": int(total),
            "budget_amd": room["budget_amd"], "round": body.round}


@app.get("/api/renders/{render_id}/image")
def render_image(render_id: str, user: User = Depends(media_user)):
    with engine().connect() as conn:
        path = conn.execute(text("""
            SELECT re.storage_path FROM renders re JOIN plans pl ON pl.id = re.plan_id
            JOIN projects p ON p.id = pl.project_id
            WHERE re.id = CAST(:id AS uuid) AND p.owner_id = :u"""), {"id": _valid_id(render_id), "u": user.id}).scalar()
    if not path:
        raise HTTPException(404, "render not found")
    return FileResponse(storage_sync.ensure(path), media_type="image/jpeg")


# ----------------------------------------------------------------------------- checklist (F-33, F-23, F-24)

@app.get("/api/projects/{project_id}/checklist")
def checklist(project_id: str, user: User = Depends(current_user)):
    with engine().connect() as conn:
        p = _own_project(conn, _valid_id(project_id), user)
        rows = conn.execute(text("""
            SELECT pi.id, pi.quantity, pi.unit_price_amd, pi.line_total_amd, pi.is_purchased, pi.placement,
                   pr.id AS product_id, pr.name, pr.product_url, pr.availability, r.name AS store,
                   used.observed_at AS used_observed_at,
                   cp.price_amd, cp.regular_price_amd, cp.promo_until, cp.observed_at
            FROM plan_items pi
            JOIN plans pl ON pl.id = pi.plan_id
            JOIN products pr ON pr.id = pi.product_id
            JOIN retailers r ON r.id = pr.retailer_id
            JOIN product_prices used ON used.id = pi.price_id
            LEFT JOIN product_current_price cp ON cp.product_id = pr.id
            WHERE pl.project_id = :p ORDER BY pi.is_purchased, pr.name"""), {"p": p["id"]}).mappings().all()
    items = []
    for r in rows:
        now = _price_info(r["observed_at"], r["price_amd"], r["regular_price_amd"], r["promo_until"])
        items.append({"id": str(r["id"]), "product_id": str(r["product_id"]), "name": r["name"],
                      "store": r["store"], "product_url": r["product_url"], "availability": r["availability"],
                      "quantity": float(r["quantity"]), "price_when_added_amd": r["unit_price_amd"],
                      "price_now_amd": now["price_amd"], "price_checked_at": now["price_checked_at"],
                      "price_is_stale": now["price_is_stale"],
                      "price_changed": now["price_amd"] is not None and now["price_amd"] != r["unit_price_amd"],
                      "is_purchased": r["is_purchased"]})
    total = sum(i["price_now_amd"] or i["price_when_added_amd"] for i in items)
    to_buy = sum(i["price_now_amd"] or i["price_when_added_amd"] for i in items if not i["is_purchased"])
    budget = p["budget_amd"]
    return {"items": items, "total_amd": total, "still_to_buy_amd": to_buy, "budget_amd": budget,
            "over_budget_amd": max(0, total - budget) if budget else None}


class ItemUpdate(BaseModel):
    is_purchased: bool


def _own_item(conn, item_id: str, user: User):
    ok = conn.execute(text("""
        SELECT pi.id, pi.plan_id FROM plan_items pi JOIN plans pl ON pl.id = pi.plan_id
        JOIN projects p ON p.id = pl.project_id WHERE pi.id = CAST(:id AS uuid) AND p.owner_id = :u"""),
        {"id": _valid_id(item_id), "u": user.id}).mappings().first()
    if ok is None:
        raise HTTPException(404, "item not found")
    return ok


@app.get("/api/photos/{photo_id}/pieces")
def photo_pieces(photo_id: str, user: User = Depends(current_user)):
    """The furniture saved in this photo, with where it stands, so the app can let you tap one."""
    with engine().connect() as conn:
        ph = _own_photo(conn, _valid_id(photo_id), user)
        rows = conn.execute(text(PRODUCT_SQL.replace("SELECT p.id,", "SELECT pi.id AS item_id, pi.placement, p.id,", 1)
                                 .replace("FROM products p", "FROM plan_items pi JOIN products p ON p.id = pi.product_id", 1) + """
            WHERE pi.target = 'furniture' AND pi.placement->>'photo_id' = :ph"""), {"ph": str(ph["id"])}).mappings().all()
    out = []
    for r in rows:
        pl = r["placement"] if isinstance(r["placement"], dict) else json.loads(r["placement"])
        out.append({"item_id": str(r["item_id"]), "x": float(pl["x"]), "y": float(pl["y"]), "flip": bool(pl.get("flip")),
                    "product": _product_json(r)})
    return out


class PieceUpdate(BaseModel):
    product_id: str
    x: float
    y: float
    flip: bool = False


@app.put("/api/plan-items/{item_id}/placement")
def move_piece(item_id: str, body: PieceUpdate, user: User = Depends(current_user)):
    """Move, flip or swap a saved piece. A swap takes the new product's current price."""
    with engine().begin() as conn:
        it = _own_item(conn, item_id, user)
        row = conn.execute(text("SELECT placement FROM plan_items WHERE id = :id"), {"id": it["id"]}).scalar_one()
        pl = row if isinstance(row, dict) else json.loads(row)
        price = conn.execute(text("SELECT price_id, price_amd FROM product_current_price WHERE product_id = CAST(:p AS uuid)"),
                             {"p": _valid_id(body.product_id)}).mappings().first()
        if price is None:
            raise HTTPException(422, "this product has no price")
        conn.execute(text("""
            UPDATE plan_items SET product_id = CAST(:prod AS uuid), price_id = :price, unit_price_amd = :up,
                   line_total_amd = :up * quantity, placement = CAST(:pl AS jsonb), reason = 'placed by the user'
            WHERE id = :id"""), {"prod": body.product_id, "price": price["price_id"], "up": price["price_amd"], "id": it["id"],
                                 "pl": json.dumps({"x": body.x, "y": body.y, "flip": body.flip, "photo_id": pl.get("photo_id")})})
        conn.execute(text("UPDATE plans SET total_amd = (SELECT COALESCE(sum(line_total_amd), 0) FROM plan_items "
                          "WHERE plan_id = :p) WHERE id = :p"), {"p": it["plan_id"]})
    return {"item_id": item_id, "product_id": body.product_id, "x": body.x, "y": body.y, "flip": body.flip}


@app.patch("/api/plan-items/{item_id}")
def update_item(item_id: str, body: ItemUpdate, user: User = Depends(current_user)):
    with engine().begin() as conn:
        _own_item(conn, item_id, user)
        conn.execute(text("UPDATE plan_items SET is_purchased = :b, purchased_at = CASE WHEN :b THEN now() END "
                          "WHERE id = CAST(:id AS uuid)"), {"b": body.is_purchased, "id": item_id})
    return {"id": item_id, "is_purchased": body.is_purchased}


@app.delete("/api/plan-items/{item_id}", status_code=204)
def delete_item(item_id: str, user: User = Depends(current_user)):
    with engine().begin() as conn:
        it = _own_item(conn, item_id, user)
        conn.execute(text("DELETE FROM plan_items WHERE id = :id"), {"id": it["id"]})
        conn.execute(text("UPDATE plans SET total_amd = (SELECT COALESCE(sum(line_total_amd), 0) FROM plan_items "
                          "WHERE plan_id = :p) WHERE id = :p"), {"p": it["plan_id"]})


# ----------------------------------------------------------------------------- the web app
# Registered last, so every /api route above wins. Only active when web/dist exists
# (after `npm run build`, or in the Docker image).

if (config.WEB_DIST / "index.html").is_file():
    _web_root = config.WEB_DIST.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def web_app(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "not found")
        target = (_web_root / path).resolve()
        if path and target.is_file() and _web_root in target.parents:
            # Vite puts a content hash in asset names, so they can be cached for a long time
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(target, headers={"Cache-Control": cache})
        return FileResponse(_web_root / "index.html", headers={"Cache-Control": "no-cache"})
