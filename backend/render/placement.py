"""
RoomVision AI - true-scale furniture placement (Track A, CPU only, no AI models).
Moved here from experiments/placement_test so the app and the scripts share one copy.

Pipeline for one product in one room photo:
  1. cutout_product()   remove the white studio background (+ the studio's own floor shadow)
  2. target_box()       work out how big the sofa must be at the chosen floor spot, in pixels,
                        from its real dimensions (cm) and the room's camera geometry
  3. harmonize()        shift the product's brightness/colour toward the room's lighting
  4. contact_shadow()   darken the floor under the sofa so it "sits" on the floor
  5. composite()        paste it in

Camera geometry (single-view metrology, pinhole camera, no camera roll):
  y_h   horizon row in pixels (where the floor's parallel lines meet)
  H_c   camera height above the floor in metres
  f     focal length in pixels
A point on the floor at image row y_b is at distance Z = f * H_c / (y_b - y_h).
At distance Z, 1 metre spans f / Z pixels.
"""

from dataclasses import dataclass
import math

import cv2
import numpy as np


# ----------------------------------------------------------------------------- data

@dataclass
class RoomCamera:
    horizon_y: float        # y_h, pixels
    camera_height_m: float  # H_c
    focal_px: float         # f

    @staticmethod
    def calibrate_height(horizon_y: float, ref_bottom_y: float, ref_top_y: float,
                         ref_height_m: float) -> float:
        """Camera height from one object of known height standing on the floor.

        For an upright object of height H whose base is at row y_b and top at row y_t:
            H_c = H * (y_b - y_h) / (y_b - y_t)
        (exact for a level camera; good enough when the object is shallow).
        """
        return ref_height_m * (ref_bottom_y - horizon_y) / (ref_bottom_y - ref_top_y)


@dataclass
class Product:
    name: str
    width_m: float    # W, along the long side
    depth_m: float    # D
    height_m: float   # H
    photo_yaw_deg: float  # how far the product photo is turned from a straight front view


# ----------------------------------------------------------------------------- 1. cutout

def cutout_mask(img_bgr: np.ndarray, white_thresh: int = 232) -> np.ndarray:
    """Foreground mask (uint8 0/1) of the product in a white-background studio photo.

    We seed GrabCut with:
      sure background  = near-white pixels connected to the image border
      probable bkgd    = light, colourless pixels (the studio shadow)
      probable fgd     = everything else
    then let GrabCut decide the edges, and keep the largest connected object.
    """
    h, w = img_bgr.shape[:2]
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)

    near_white = (gray >= white_thresh).astype(np.uint8)
    n, labels = cv2.connectedComponents(near_white)
    border_labels = set(np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]])))
    border_labels.discard(0)
    sure_bg = np.isin(labels, list(border_labels))

    # The studio's floor shadow is light and colourless, but so is a cream or light-grey sofa.
    # The shadow lies on the floor, i.e. BELOW the sofa: so a pale pixel counts as probable
    # shadow only if it is below the lowest clearly-coloured/dark pixel (legs, seat edge) of
    # its column. Columns with nothing clear use the sofa's overall leg line.
    light_colourless = (hsv[..., 1] < 28) & (gray > 150) & ~sure_bg
    clear = ~sure_bg & ((gray < 150) | (hsv[..., 1] >= 28))
    rows = np.arange(h)[:, None]
    has = clear.any(axis=0)
    lowest = np.where(has, h - 1 - np.argmax(clear[::-1], axis=0), -1)
    if has.any():
        leg_line = int(np.percentile(lowest[has], 90))
        lowest = np.where(has, lowest, leg_line)
        shadow_like = light_colourless & (rows > lowest[None, :] + 2)
    else:
        shadow_like = np.zeros_like(light_colourless)      # an all-pale product: no shadow guess

    mask = np.full((h, w), cv2.GC_PR_FGD, np.uint8)
    mask[shadow_like] = cv2.GC_PR_BGD
    mask[sure_bg] = cv2.GC_BGD
    if not (mask != cv2.GC_BGD).any():
        return np.zeros((h, w), np.uint8)          # nothing but white

    bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(img_bgr, mask, None, bgd, fgd, 5, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return np.zeros((h, w), np.uint8)
    fg = np.isin(mask, [cv2.GC_FGD, cv2.GC_PR_FGD]).astype(np.uint8)

    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(fg)
    if n > 1:
        biggest = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        fg = (labels == biggest).astype(np.uint8)
    return fg


def mask_to_bgra(img_bgr: np.ndarray, fg: np.ndarray) -> np.ndarray:
    """Cut the image to the mask's box, with a soft 1-2 px edge as transparency."""
    alpha = cv2.GaussianBlur(fg.astype(np.float32), (0, 0), 1.0)
    alpha = np.clip(alpha * 255, 0, 255).astype(np.uint8)
    ys, xs = np.where(fg > 0)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    bgra = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2BGRA)
    bgra[..., 3] = alpha
    return bgra[y0:y1, x0:x1]


def cutout_product(img_bgr: np.ndarray, white_thresh: int = 232) -> np.ndarray:
    """Return a BGRA image of the product with a transparent background."""
    fg = cutout_mask(img_bgr, white_thresh)
    if not fg.any():
        raise ValueError("no product found in the photo")
    return mask_to_bgra(img_bgr, fg)


# ----------------------------------------------------------------------------- 2. size

def target_box(cam: RoomCamera, prod: Product, contact_y: float) -> dict:
    """Pixel size of the product when its front edge touches the floor at row contact_y."""
    if contact_y <= cam.horizon_y + 1:
        raise ValueError("Contact point must be below the horizon (on the floor).")
    yaw = math.radians(prod.photo_yaw_deg)
    # footprint of the turned sofa: across the image and into the room
    across_m = prod.width_m * math.cos(yaw) + prod.depth_m * math.sin(yaw)
    into_m = prod.width_m * math.sin(yaw) + prod.depth_m * math.cos(yaw)

    z_front = cam.focal_px * cam.camera_height_m / (contact_y - cam.horizon_y)
    z_back = z_front + into_m
    z_mid = z_front + into_m / 2

    width_px = cam.focal_px * across_m / z_mid
    # the top of the backrest is at the back of the sofa
    top_y = cam.horizon_y + cam.focal_px * (cam.camera_height_m - prod.height_m) / z_back
    height_px = contact_y - top_y
    floor_back_y = cam.horizon_y + cam.focal_px * cam.camera_height_m / z_back
    return {
        "width_px": width_px,
        "height_px": height_px,
        "floor_back_y": floor_back_y,
        "distance_m": z_front,
        "px_per_m_at_front": cam.focal_px / z_front,
    }


# ----------------------------------------------------------------------------- 3. light

def harmonize(product_bgra: np.ndarray, room_bgr: np.ndarray, region: tuple,
              strength: float = 0.6) -> np.ndarray:
    """Move the product's brightness and colour cast toward the room around `region`.

    Works in Lab: L = brightness, a/b = colour. Studio photos are bright and neutral;
    rooms are darker and often warm. We scale L by the ratio of room brightness to a
    neutral reference and add part of the room's colour cast.
    """
    x0, y0, x1, y1 = [int(v) for v in region]
    h, w = room_bgr.shape[:2]
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    room_lab = cv2.cvtColor(room_bgr[y0:y1, x0:x1], cv2.COLOR_BGR2LAB).astype(np.float32)
    room_L = np.median(room_lab[..., 0])
    room_a = np.median(room_lab[..., 1]) - 128
    room_b = np.median(room_lab[..., 2]) - 128

    lab = cv2.cvtColor(product_bgra[..., :3], cv2.COLOR_BGR2LAB).astype(np.float32)
    # studio light ~ L 200 on a white sweep; rooms are usually 110-190
    gain = np.clip(room_L / 185.0, 0.55, 1.05)
    gain = 1 + (gain - 1) * strength
    lab[..., 0] *= gain
    lab[..., 1] += room_a * 0.6 * strength
    lab[..., 2] += room_b * 0.6 * strength
    out = product_bgra.copy()
    out[..., :3] = cv2.cvtColor(np.clip(lab, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)
    return out


# ----------------------------------------------------------------------------- 4. shadow

def contact_shadow(room_shape: tuple, alpha: np.ndarray, x: int, contact_y: int,
                   floor_back_y: int, darkness: float = 0.7) -> np.ndarray:
    """Return a multiply-map (1 = no change, <1 = darker) for the floor under the product.

    The shadow lies ON THE FLOOR, between the front contact row and the row where the
    back of the sofa meets the floor (floor_back_y). Most of it is hidden by the sofa
    itself; what shows is the dark gap under the base and around the legs - which is
    exactly what makes furniture look grounded.

    We take the silhouette of the product's lower part (base + legs), squash it into
    that floor band, and blur it twice: tightly (contact occlusion) and widely
    (soft ambient light).
    """
    H, W = room_shape[:2]
    ph, pw = alpha.shape
    a = alpha > 128
    y_top = contact_y - ph

    # Bottom edge of the silhouette, column by column (the underside of the base and legs).
    pts = []
    for c in range(0, pw, 2):
        rows = np.where(a[:, c])[0]
        if rows.size:
            pts.append((x + c, y_top + rows.max()))
    if len(pts) < 3:
        return np.ones((H, W), np.float32)
    pts = np.array(pts, np.int32)

    # Only points that are ON the floor cast the contact shadow. On the floor means between the
    # row where the back meets the floor and the front contact row. For a sofa that is almost
    # every column (the base is just above the floor); for a table with frame legs, the columns
    # between the legs end at the underside of the top, which hangs in the air: leaving those out
    # keeps the floor between the legs visible instead of filling it with a dark block.
    # "Close to the floor" also counts: a sofa base on short legs is within about a third of the
    # piece's height above the front contact row; a table top is much higher than that.
    tol = max(2, int(0.03 * ph))
    on_floor = pts[(pts[:, 1] >= floor_back_y - tol) | (contact_y - pts[:, 1] <= 0.35 * ph)]
    if len(on_floor) >= 3:
        pts = on_floor

    # The convex hull of that edge spans the floor area hidden under the furniture.
    under = np.zeros((H, W), np.float32)
    cv2.fillConvexPoly(under, cv2.convexHull(pts), 1.0)

    # Contact shadow is dark only close to the furniture itself (under a sofa base the gap is a
    # few pixels high); in the open floor between table legs it fades out.
    body = np.zeros((H, W), np.uint8)
    _paste_gray(body, a.astype(np.uint8), x, y_top)
    dist = cv2.distanceTransform(1 - body, cv2.DIST_L2, 3)
    near = np.exp(-dist / max(3.0, 0.10 * pw))

    # Soft ambient footprint: the same area, reaching back to where the back meets the floor.
    hull = cv2.convexHull(pts).reshape(-1, 2)
    back = hull.copy()
    back[:, 1] = np.minimum(back[:, 1], floor_back_y)
    foot = np.zeros((H, W), np.float32)
    cv2.fillConvexPoly(foot, cv2.convexHull(np.vstack([hull, back]).astype(np.int32)), 1.0)

    tight = cv2.GaussianBlur(under * near, (0, 0), max(1.2, pw * 0.006))
    wide = cv2.GaussianBlur(foot, (0, 0), max(4.0, pw * 0.04))
    shade = np.clip(0.75 * tight + 0.45 * wide, 0, 1)
    return 1.0 - darkness * shade


def _paste_gray(canvas, patch, x, y):
    H, W = canvas.shape
    ph, pw = patch.shape
    cx0, cy0 = max(0, x), max(0, y)
    cx1, cy1 = min(W, x + pw), min(H, y + ph)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    canvas[cy0:cy1, cx0:cx1] = np.maximum(
        canvas[cy0:cy1, cx0:cx1], patch[cy0 - y: cy1 - y, cx0 - x: cx1 - x])


# ----------------------------------------------------------------------------- 5. all

def place(room_bgr: np.ndarray, product_bgra: np.ndarray, cam: RoomCamera, prod: Product,
          center_x: float, contact_y: float, flip: bool = False) -> tuple:
    """Place the product with its front at (center_x, contact_y). Returns (image, info)."""
    box = target_box(cam, prod, contact_y)
    w_px, h_px = int(round(box["width_px"])), int(round(box["height_px"]))
    src = product_bgra[:, ::-1] if flip else product_bgra
    scaled = cv2.resize(src, (w_px, h_px), interpolation=cv2.INTER_AREA)

    x = int(round(center_x - w_px / 2))
    y_top = int(round(contact_y - h_px))
    region = (x - w_px * 0.3, y_top - h_px * 0.2, x + w_px * 1.3, contact_y + h_px * 0.3)
    scaled = harmonize(scaled, room_bgr, region)

    out = room_bgr.astype(np.float32)
    shade = contact_shadow(room_bgr.shape, scaled[..., 3], x, int(contact_y),
                           int(box["floor_back_y"]))
    out *= shade[..., None]

    H, W = room_bgr.shape[:2]
    x0, y0 = max(0, x), max(0, y_top)
    x1, y1 = min(W, x + w_px), min(H, y_top + h_px)
    patch = scaled[y0 - y_top: y1 - y_top, x0 - x: x1 - x].astype(np.float32)
    a = patch[..., 3:4] / 255.0
    out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1 - a) + patch[..., :3] * a

    natural_aspect = product_bgra.shape[0] / product_bgra.shape[1]
    info = dict(box)
    info["vertical_squash"] = (h_px / w_px) / natural_aspect
    return np.clip(out, 0, 255).astype(np.uint8), info
