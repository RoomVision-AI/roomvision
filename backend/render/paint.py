"""Paint a wall (F-13): the user taps a wall, we find the wall area around the tap, and
recolour it while keeping the photo's light and shadow.

Finding the wall without a segmentation model (that comes with F-11):
  1. work on a smaller copy (max 800 px) in Lab colour space, lightly smoothed
  2. edges (Canny) act as fences: the fill cannot cross a picture frame, a door frame,
     the line where wall meets ceiling or floor
  3. flood-fill from the tapped point, allowing only small colour steps between neighbours
  4. tidy the result (close small gaps, fill holes left by switches or nails), scale it
     back up and feather the edge by 1-2 px
Recolouring in Lab: the new colour's a/b (hue) replace the wall's, and lightness is
rescaled so that the wall's average lightness becomes the paint's lightness while every
shadow and highlight stays where it was.
"""
from __future__ import annotations

import cv2
import numpy as np

WORK_SIDE = 800
COLOUR_STEP = (5, 4, 4)      # allowed Lab difference between neighbouring pixels
MIN_SHARE = 0.003            # a tap that finds less than 0.3 % of the photo is not a wall
SMALL_HOLE_SHARE = 0.002     # holes smaller than 0.2 % of the photo get painted over
NEUTRAL_CHROMA = 8.0         # below this the wall is grey/white (OpenCV 8-bit Lab units)
NEUTRAL_TOLERANCE = 8.0      # grey walls: allowed a/b difference from the tapped spot
HUE_TOLERANCE_DEG = 14.0     # coloured walls: allowed hue difference
CHROMA_RANGE = (0.45, 2.4)   # coloured walls: allowed saturation, relative to the tapped spot


def hex_to_bgr(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    if len(c) != 6:
        raise ValueError("colour must look like #a1b2c3")
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    return b, g, r


def wall_mask(img_bgr: np.ndarray, x: float, y: float) -> np.ndarray:
    """uint8 mask (0..255, feathered) of the wall region around (x, y), full size."""
    h, w = img_bgr.shape[:2]
    s = min(1.0, WORK_SIDE / max(h, w))
    small = cv2.resize(img_bgr, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA) if s < 1 else img_bgr.copy()
    sh, sw = small.shape[:2]
    sx, sy = int(np.clip(x * s, 0, sw - 1)), int(np.clip(y * s, 0, sh - 1))

    lab = cv2.cvtColor(cv2.bilateralFilter(small, 7, 30, 7), cv2.COLOR_BGR2LAB)
    edges = cv2.Canny(cv2.GaussianBlur(lab[..., 0], (3, 3), 0), 40, 110)
    edges = cv2.dilate(edges, np.ones((2, 2), np.uint8))
    edges[sy, sx] = 0                                   # never fence in the tapped pixel itself

    ff = np.zeros((sh + 2, sw + 2), np.uint8)
    ff[1:-1, 1:-1][edges > 0] = 1                       # fences
    cv2.floodFill(lab, ff, (sx, sy), (0, 0, 0), COLOUR_STEP, COLOUR_STEP,
                  4 | cv2.FLOODFILL_MASK_ONLY | (255 << 8))
    region = (ff[1:-1, 1:-1] == 255).astype(np.uint8)
    # Stay with the tapped colour. Lamp light makes a wall brighter AND more saturated but
    # keeps its hue, so for coloured walls we compare hue (the colour's direction) and allow
    # saturation to vary; grey/white walls have no reliable hue, so there we compare a/b directly.
    # Lightness is ignored here: shadows are fine (the edge fences stop real boundaries).
    win = lab[max(0, sy - 3):sy + 4, max(0, sx - 3):sx + 4].reshape(-1, 3).astype(np.float32)
    sa, sb = win[:, 1].mean() - 128, win[:, 2].mean() - 128
    a, b = lab[..., 1].astype(np.float32) - 128, lab[..., 2].astype(np.float32) - 128
    seed_c, chroma = float(np.hypot(sa, sb)), np.hypot(a, b)
    close = np.hypot(a - sa, b - sb) <= max(NEUTRAL_TOLERANCE, 0.5 * seed_c)
    if seed_c < NEUTRAL_CHROMA:
        far = ~close
    else:
        dh = np.abs((np.degrees(np.arctan2(b, a) - np.arctan2(sb, sa)) + 180) % 360 - 180)
        same_hue = (dh <= HUE_TOLERANCE_DEG) & (chroma >= seed_c * CHROMA_RANGE[0]) & (chroma <= seed_c * CHROMA_RANGE[1])
        far = ~(same_hue | close)
    region[far] = 0
    n, labels = cv2.connectedComponents(region, connectivity=4)
    if labels[sy, sx] == 0:
        return np.zeros((h, w), np.uint8)
    region = (labels == labels[sy, sx]).astype(np.uint8)
    region = cv2.morphologyEx(region, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    # fill SMALL holes only (light switches, nails, marks). Big holes are things on the wall
    # (pictures, mirrors, windows) and must stay unpainted.
    n, labels, stats, _ = cv2.connectedComponentsWithStats(1 - region, connectivity=4)
    small_hole = (stats[:, cv2.CC_STAT_AREA] < SMALL_HOLE_SHARE * sh * sw)
    touches = np.zeros(n, bool)
    touches[np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))] = True
    fill = small_hole & ~touches
    fill[0] = False if region[labels == 0].any() else fill[0]
    region = region | fill[labels].astype(np.uint8)
    if region.mean() < MIN_SHARE:
        return np.zeros((h, w), np.uint8)
    big = cv2.resize(region * 255, (w, h), interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(big, (0, 0), 1.2)


def apply_paint(img_bgr: np.ndarray, mask: np.ndarray, color: str) -> np.ndarray:
    """Recolour the masked area with the paint colour, keeping the photo's shading."""
    if not mask.any():
        return img_bgr
    lab = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    target = cv2.cvtColor(np.uint8([[hex_to_bgr(color)]]), cv2.COLOR_BGR2LAB)[0, 0].astype(np.float32)
    inside = mask > 127
    mean_l = float(lab[..., 0][inside].mean()) if inside.any() else 128.0
    out = lab.copy()
    out[..., 0] = np.clip(lab[..., 0] * (target[0] / max(mean_l, 1.0)), 0, 255)
    out[..., 1] = target[1] + (lab[..., 1] - lab[..., 1][inside].mean()) * 0.25
    out[..., 2] = target[2] + (lab[..., 2] - lab[..., 2][inside].mean()) * 0.25
    painted = cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)
    a = (mask.astype(np.float32) / 255.0)[..., None]
    return (img_bgr * (1 - a) + painted * a).astype(np.uint8)
