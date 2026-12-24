"""A room photo as it currently looks in the user's plan: wall paint first, then every
saved piece of furniture, far ones first so nearer pieces cover them. A new piece being
tried ('extra') is drawn in the right order among them."""
from __future__ import annotations

from app.storage_sync import ensure

import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from sqlalchemy import text

from render.paint import apply_paint
from render.placement import RoomCamera
from render.service import NotPlaceable, load_catalog_product, render_on_photo


@dataclass
class Piece:
    product_id: str
    x: float
    y: float
    flip: bool = False


def camera_of(photo) -> RoomCamera:
    return RoomCamera(float(photo["horizon_y"]), float(photo["camera_height_m"]), float(photo["focal_px"]))


def saved_pieces(conn, photo_id, exclude_item: str | None = None) -> list[Piece]:
    """Saved furniture in this photo; exclude_item leaves out the piece being moved or swapped."""
    rows = conn.execute(text("""
        SELECT pi.product_id, pi.placement FROM plan_items pi
        WHERE pi.target = 'furniture' AND pi.placement->>'photo_id' = :ph
          AND (CAST(:ex AS uuid) IS NULL OR pi.id <> CAST(:ex AS uuid))
        ORDER BY (pi.placement->>'y')::float"""), {"ph": str(photo_id), "ex": exclude_item}).all()
    out = []
    for product_id, pl in rows:
        pl = pl if isinstance(pl, dict) else json.loads(pl)
        out.append(Piece(str(product_id), float(pl["x"]), float(pl["y"]), bool(pl.get("flip"))))
    return out


def compose(conn, data_dir: Path, photo, extra: Piece | None = None,
            with_furniture: bool = True, exclude_item: str | None = None) -> tuple[np.ndarray, dict | None]:
    """Returns (image, info about 'extra' or None). Raises like render_on_photo for 'extra'."""
    img = cv2.imread(str(ensure(photo["storage_path"], data_dir)))
    for mask_path, color in conn.execute(text(
            "SELECT mask_path, color_hex FROM paint_layers WHERE room_photo_id = :p ORDER BY created_at"),
            {"p": photo["id"]}).all():
        mask = cv2.imread(str(ensure(mask_path, data_dir)), cv2.IMREAD_GRAYSCALE)
        if mask is not None and mask.shape == img.shape[:2]:
            img = apply_paint(img, mask, color)
    if not with_furniture:
        return img, None

    cam = camera_of(photo)
    pieces = [(p, False) for p in saved_pieces(conn, photo["id"], exclude_item)]
    if extra is not None:
        pieces.append((extra, True))
    pieces.sort(key=lambda t: t[0].y)                     # far (higher in the photo) first
    cache, extra_info = {}, None
    for piece, is_extra in pieces:
        try:
            item = cache.get(piece.product_id) or load_catalog_product(conn, data_dir, product_id=piece.product_id)
            cache[piece.product_id] = item
            img, info = render_on_photo(img, cam, item, piece.x, piece.y, piece.flip)
            if is_extra:
                extra_info = info
        except (NotPlaceable, LookupError, ValueError):
            if is_extra:
                raise
            continue                                       # a saved piece that can no longer be drawn
    return img, extra_info
