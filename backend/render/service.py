"""Render helpers shared by the command line and the API."""
from __future__ import annotations

from app.storage_sync import ensure

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from sqlalchemy import text

from render.placement import Product, RoomCamera, place

DEFAULT_PHOTO_YAW = 20.0     # used when a product's photo angle is unknown


class NotPlaceable(Exception):
    """The product lacks a size or a cutout, so it cannot be placed at true scale."""


@dataclass
class CatalogProduct:
    id: str
    external_id: str
    name: str
    product: Product
    cutout: np.ndarray
    price_amd: int | None
    price_id: str | None


def load_catalog_product(conn, data_dir: Path, product_id: str | None = None,
                         external_id: str | None = None) -> CatalogProduct:
    r = conn.execute(text("""
        SELECT p.id, p.external_id, p.name, p.width_cm, p.depth_cm, p.height_cm,
               i.cutout_path, i.camera_yaw_deg, cp.price_amd, cp.price_id
        FROM products p
        LEFT JOIN product_images i ON i.product_id = p.id AND i.cutout_path IS NOT NULL
        LEFT JOIN product_current_price cp ON cp.product_id = p.id
        WHERE (CAST(:id AS uuid) IS NULL OR p.id = CAST(:id AS uuid))
          AND (CAST(:ext AS text) IS NULL OR p.external_id = :ext)
        LIMIT 1"""), {"id": product_id, "ext": external_id}).mappings().first()
    if r is None:
        raise LookupError("product not found")
    if not (r["width_cm"] and r["depth_cm"] and r["height_cm"]):
        raise NotPlaceable("this product has no size yet, so it cannot be placed at true scale")
    if not r["cutout_path"]:
        raise NotPlaceable("this product has no cutout yet")
    cut = cv2.imread(str(ensure(r["cutout_path"], data_dir)), cv2.IMREAD_UNCHANGED)
    if cut is None:
        raise NotPlaceable("the cutout file is missing on this server")
    yaw = float(r["camera_yaw_deg"]) if r["camera_yaw_deg"] is not None else DEFAULT_PHOTO_YAW
    prod = Product(r["name"], float(r["width_cm"]) / 100, float(r["depth_cm"]) / 100,
                   float(r["height_cm"]) / 100, yaw)
    return CatalogProduct(str(r["id"]), r["external_id"], r["name"], prod, cut,
                          r["price_amd"], str(r["price_id"]) if r["price_id"] else None)


def render_on_photo(room_bgr: np.ndarray, camera: RoomCamera, item: CatalogProduct,
                    x: float, y: float, flip: bool = False) -> tuple[np.ndarray, dict]:
    """Place the product with the middle of its front edge at (x, y) on the floor."""
    if y <= camera.horizon_y + 2:
        raise ValueError("tap lower: the sofa's front edge must be on the floor, below eye level")
    image, info = place(room_bgr, item.cutout, camera, item.product, x, y, flip=flip)
    return image, {"distance_m": round(info["distance_m"], 2), "width_px": round(info["width_px"]),
                   "height_px": round(info["height_px"])}
