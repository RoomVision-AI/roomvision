"""Make one cutout per product from its white-background photos, and pick the best photo.

For every candidate photo we cut the product out and check:
  * cropped:    the product touches the photo's edge (part of the sofa is missing)
  * small:      the product fills too little of the photo (a detail shot, or far away)
  * ragged:     the cut-out shape is full of holes or bits (cream sofa on white, etc.)
  * proportions: the outline's width / height must be possible for a sofa of this size
                 seen from some angle; this also gives an estimate of that angle
                 (camera_yaw_deg), which the placement needs.
The best-scoring photo wins; products whose best score is low are flagged for review.
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from render.placement import cutout_mask, mask_to_bgra

CORNER_DEPTH_CM = 150   # deeper than this = corner / L-shaped sofa: not a simple box
YAW_LIMIT = 60          # an estimate at (or near) the limit means the outline does not fit
MAX_SIDE = 900          # cutouts are made at this size: plenty for phone photos, and fast
REVIEW_BELOW = 0.5      # products whose best photo scores lower than this are flagged
# How far each store's studio camera looks down at the product, in degrees. Calibrated on
# Vega's HOBEL Elisa photo (turned 25 deg, measured outline 1.74 wide per 1 high -> 15 deg).
STORE_PITCH_DEG = {"vega": 15.0}
DEFAULT_PITCH_DEG = 10.0


@dataclass
class Candidate:
    image_id: str
    position: int
    score: float
    yaw_deg: float | None
    problems: list[str] = field(default_factory=list)
    bgra: np.ndarray | None = None


def shrink(img: np.ndarray, max_side: int = MAX_SIDE) -> np.ndarray:
    h, w = img.shape[:2]
    s = max_side / max(h, w)
    return cv2.resize(img, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA) if s < 1 else img


def estimate_yaw(aspect: float, w: float, d: float, h: float,
                 pitch_deg: float = DEFAULT_PITCH_DEG) -> tuple[float, float]:
    """Angle (0-60 deg) at which a W x D x H box, photographed from pitch_deg above, has an
    outline aspect = width / height. Returns (yaw_deg, relative error).

    Outline of the turned box (no perspective):
        width  = W cos(yaw) + D sin(yaw)
        height = H cos(pitch) + (W sin(yaw) + D cos(yaw)) sin(pitch)   <- the top surface shows
    It is an estimate: the team can correct it with 'render.cli choose --yaw'."""
    p = math.radians(pitch_deg)
    best = (0.0, float("inf"))
    for deg in range(0, 61):
        t = math.radians(deg)
        expected = (w * math.cos(t) + d * math.sin(t)) / (
            h * math.cos(p) + (w * math.sin(t) + d * math.cos(t)) * math.sin(p))
        err = abs(expected - aspect) / expected
        if err < best[1]:
            best = (float(deg), err)
    return best


def evaluate(img_bgr: np.ndarray, image_id: str, position: int,
             dims_cm: tuple[float, float, float] | None,
             pitch_deg: float = DEFAULT_PITCH_DEG, min_solidity: float = 0.55) -> Candidate:
    img = shrink(img_bgr)
    fg = cutout_mask(img)
    if not fg.any():
        return Candidate(image_id, position, -9.0, None, ["no product found"])
    h, w = fg.shape
    ys, xs = np.where(fg > 0)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    margin = max(2, int(0.006 * max(w, h)))
    score, problems = 1.0, []

    if x0 <= margin or y0 <= margin or x1 >= w - margin or y1 >= h - margin:
        score -= 1.0
        problems.append("cropped at the photo edge")
    fill = fg.sum() / (w * h)
    if fill < 0.08:
        score -= 0.6
        problems.append(f"small in the photo ({fill:.0%})")
    contours, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    hull_area = cv2.contourArea(cv2.convexHull(max(contours, key=cv2.contourArea)))
    solidity = fg.sum() / hull_area if hull_area else 0
    if solidity < min_solidity:
        score -= 0.5
        problems.append(f"ragged outline (solidity {solidity:.2f})")

    # cutaway drawings (bright cyan / pink foam layers) are not photos of the product
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)[fg > 0]
    hue, sat, val = hsv[:, 0], hsv[:, 1], hsv[:, 2]
    vivid = (sat > 110) & (val > 150) & (((hue >= 80) & (hue <= 105)) | ((hue >= 140) & (hue <= 175)))
    if vivid.mean() > 0.08:
        score -= 1.2
        problems.append(f"looks like a drawing, not a photo ({vivid.mean():.0%} bright cyan/pink)")

    yaw = None
    if dims_cm and all(dims_cm) and dims_cm[1] > CORNER_DEPTH_CM:
        yaw = 0.0                     # corner sofas: not a box; Vega shows them from the front
        problems.append("corner sofa: angle not estimated (front view assumed)")
    elif dims_cm and all(dims_cm):
        aspect = (x1 - x0) / (y1 - y0)
        yaw, err = estimate_yaw(aspect, *dims_cm, pitch_deg=pitch_deg)
        if err > 0.25:
            score -= 0.55
            problems.append(f"proportions do not match the size ({err:.0%} off)")
            yaw = None
        elif yaw >= YAW_LIMIT - 5:
            score -= 0.45
            problems.append(f"angle at the limit ({yaw:g} deg): opened bed, top view or unusual shot?")
    score -= 0.02 * position          # store's first photos are usually the main shots
    return Candidate(image_id, position, round(score, 3), yaw, problems, mask_to_bgra(img, fg))


def choose_best(candidates: list[Candidate]) -> Candidate | None:
    usable = [c for c in candidates if c.bgra is not None]
    return max(usable, key=lambda c: c.score) if usable else None


# Tables, stools and open shelving are a top plus thin legs or frames: their outline is
# naturally far from solid, so the "ragged outline" check is much looser for them.
OPEN_FRAME_WORDS = ("table", "stool", "tv", "shelf", "shelving", "console", "desk", "rack", "bar-chair")


def min_solidity_for(category: str | None) -> float:
    return 0.25 if category and any(w in category for w in OPEN_FRAME_WORDS) else 0.55


def build_cutouts(engine, data_dir: Path, retailer: str, redo: bool = False,
                  only_sku: str | None = None) -> list[dict]:
    """For each active product of the store: evaluate its white-background photos, save the
    best cutout as PNG, and record it (cutout_path, camera_yaw_deg) in product_images."""
    from sqlalchemy import text
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT p.id, p.external_id, p.name, p.width_cm, p.depth_cm, p.height_cm, c.slug AS category,
                   i.id AS image_id, i.position, i.storage_path,
                   EXISTS (SELECT 1 FROM product_images x
                           WHERE x.product_id = p.id AND x.cutout_path IS NOT NULL) AS has_cutout
            FROM products p
            JOIN retailers r ON r.id = p.retailer_id
            JOIN categories c ON c.id = p.category_id
            JOIN product_images i ON i.product_id = p.id
            WHERE r.name = :r AND p.is_active AND i.view_type = 'product_white_bg'
              AND i.storage_path IS NOT NULL AND (CAST(:sku AS text) IS NULL OR p.external_id = :sku)
            ORDER BY p.external_id, i.position"""), {"r": retailer, "sku": only_sku}).mappings().all()

    by_product: dict[str, list] = {}
    for r in rows:
        by_product.setdefault(str(r["id"]), []).append(r)

    out_dir = data_dir / "cutouts" / retailer.lower()
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for n, (pid, imgs) in enumerate(by_product.items(), 1):
        first = imgs[0]
        if first["has_cutout"] and not redo:
            continue
        dims = (_f(first["width_cm"]), _f(first["depth_cm"]), _f(first["height_cm"]))
        dims = dims if all(dims) else None
        cands = []
        for r in imgs:
            img = cv2.imread(str(data_dir / r["storage_path"]))
            if img is None:
                continue
            cands.append(evaluate(img, str(r["image_id"]), r["position"], dims,
                                  STORE_PITCH_DEG.get(retailer.lower(), DEFAULT_PITCH_DEG),
                                  min_solidity=min_solidity_for(first["category"])))
        best = choose_best(cands)
        result = {"external_id": first["external_id"], "name": first["name"], "dims": dims,
                  "candidates": len(cands), "score": None, "yaw_deg": None, "problems": "",
                  "cutout_path": None, "review": True}
        if best is not None:
            path = out_dir / f"{first['external_id']}.png"
            cv2.imwrite(str(path), best.bgra)
            rel = path.relative_to(data_dir).as_posix()
            with engine.begin() as conn:
                conn.execute(text("UPDATE product_images SET cutout_path = NULL WHERE product_id = :p"), {"p": pid})
                conn.execute(text("UPDATE product_images SET cutout_path = :c, camera_yaw_deg = :y WHERE id = :i"),
                             {"c": rel, "y": best.yaw_deg, "i": best.image_id})
            result.update(score=best.score, yaw_deg=best.yaw_deg, problems="; ".join(best.problems),
                          cutout_path=rel, review=best.score < REVIEW_BELOW or dims is None,
                          position=best.position)
        flag = "REVIEW" if result["review"] else "ok    "
        print(f"[{n}/{len(by_product)}] {flag} {first['external_id']}  score {result['score']}  "
              f"yaw {result['yaw_deg']}  {result['problems']}")
        results.append(result)

    if results:
        with (out_dir / "review.csv").open("w", newline="", encoding="utf-8-sig") as f:
            wr = csv.DictWriter(f, fieldnames=["external_id", "review", "score", "yaw_deg", "position",
                                               "candidates", "problems", "name", "cutout_path"],
                                extrasaction="ignore")
            wr.writeheader()
            wr.writerows(results)
    return results


def contact_sheet(results: list[dict], data_dir: Path, out_path: Path, cols: int = 8) -> Path:
    """All cutouts on one image, on light grey (so white edges show), doubtful ones in red."""
    cw, ch, pad = 240, 210, 8
    rows = math.ceil(len(results) / cols) or 1
    sheet = np.full((rows * ch + pad, cols * cw + pad, 3), 225, np.uint8)
    for k, r in enumerate(sorted(results, key=lambda r: (not r["review"], r["external_id"]))):
        x, y = pad + (k % cols) * cw, pad + (k // cols) * ch
        cell = np.full((ch - pad, cw - pad, 3), 200, np.uint8)
        if r["cutout_path"]:
            img = cv2.imread(str(data_dir / r["cutout_path"]), cv2.IMREAD_UNCHANGED)
            if img is not None:
                s = min((cw - pad - 10) / img.shape[1], (ch - pad - 50) / img.shape[0])
                img = cv2.resize(img, (max(1, int(img.shape[1] * s)), max(1, int(img.shape[0] * s))))
                a = img[..., 3:4] / 255.0
                oy, ox = 5, (cell.shape[1] - img.shape[1]) // 2
                roi = cell[oy:oy + img.shape[0], ox:ox + img.shape[1]]
                roi[:] = (roi * (1 - a) + img[..., :3] * a).astype(np.uint8)
        dims = "x".join(f"{v:g}" for v in r["dims"]) if r["dims"] else "no size"
        yaw = "?" if r["yaw_deg"] is None else f"{r['yaw_deg']:g}"
        cv2.putText(cell, f"{r['external_id']}  s={r['score']}", (5, ch - pad - 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (20, 20, 20), 1, cv2.LINE_AA)
        cv2.putText(cell, f"{dims} cm  yaw {yaw}", (5, ch - pad - 10),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.42, (20, 20, 20), 1, cv2.LINE_AA)
        if r["review"]:
            cv2.rectangle(cell, (0, 0), (cell.shape[1] - 1, cell.shape[0] - 1), (0, 0, 220), 4)
        sheet[y:y + ch - pad, x:x + cw - pad] = cell
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), sheet, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return out_path


def _f(v):
    return None if v is None else float(v)
