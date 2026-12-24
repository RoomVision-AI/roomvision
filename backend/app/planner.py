"""'Furnish it for me': choose a set of furniture for a room and lay it out on the floor.

Choosing (F-29 / F-30) is a multiple-choice knapsack problem:
  - every category the room needs is a group (sofa, armchair, coffee table, ...);
  - from each group take at most one product;
  - the total price must stay within the money left in the budget;
  - maximise the total value, where a product's value is
        category weight      (the room's most important category counts most)
      + style bonus          (the product carries the style chosen in setup)
      + quality proxy        (a little extra for spending the budget rather than leaving it unused)
      + a small, repeatable "taste" variation, so 'Try another set' gives a different good set.
It is solved exactly by dynamic programming over the budget in steps of 1,000 AMD
(at most 5,000 budget cells x a few hundred products: instant).

Laying out uses the same camera model as the renderer: each piece gets a spot on the floor,
the main piece further back, smaller ones nearer, moved back if it would not fit in the photo.
"""
from __future__ import annotations

import hashlib
import math

import cv2
import numpy as np
from dataclasses import dataclass

from render.placement import Product, RoomCamera, target_box

PRICE_STEP = 1000            # AMD per dynamic-programming cell
MAX_PIECES = 3
CATEGORY_WEIGHTS = [10.0, 4.5, 3.0, 2.0]   # the main piece outweighs the next two together
STYLE_BONUS = 2.0
QUALITY_WEIGHT = 1.5
TASTE_JITTER = 1.2
REPEAT_PENALTY = 3.0         # 'Try another set': pieces from the last suggestion count less
WALL_MARGIN_M = 0.3          # leave at least this much of the room's long wall free


@dataclass
class Candidate:
    product_id: str
    name: str
    category: str
    price_amd: int
    width_m: float
    depth_m: float
    height_m: float
    yaw_deg: float
    styles: tuple[str, ...] = ()


@dataclass
class Pick:
    candidate: Candidate
    value: float


def _taste(product_id: str, round_no: int) -> float:
    """Deterministic number in [-1, 1] per product and round (no randomness in tests)."""
    h = hashlib.sha256(f"{product_id}:{round_no}".encode()).digest()
    return int.from_bytes(h[:4], "big") / 0xFFFFFFFF * 2 - 1


def value_of(c: Candidate, weight: float, style: str | None, budget: int | None, round_no: int,
             avoid: frozenset[str] = frozenset()) -> float:
    v = weight
    if c.product_id in avoid:
        v -= REPEAT_PENALTY
    if style and style in c.styles:
        v += STYLE_BONUS
    if budget:
        v += QUALITY_WEIGHT * min(c.price_amd / budget, 1.0)
    if round_no:
        v += TASTE_JITTER * _taste(c.product_id, round_no)
    return v


def choose(groups: list[list[Candidate]], budget: int | None, style: str | None = None,
           round_no: int = 0, avoid: frozenset[str] = frozenset()) -> list[Pick]:
    """Best set: at most one product per group (groups in order of importance), total <= budget.
    Without a budget: the best-valued mid-priced product of each group."""
    groups = [g for g in groups if g][:MAX_PIECES]
    weights = CATEGORY_WEIGHTS
    if budget is None:
        picks = []
        for gi, g in enumerate(groups):
            prices = sorted(c.price_amd for c in g)
            median = prices[len(prices) // 2]
            # without a budget, prefer the middle of the range: neither the cheapest nor the most expensive
            best = max(g, key=lambda c: value_of(c, weights[gi], style, None, round_no, avoid)
                       - abs(math.log(c.price_amd / median)))
            picks.append(Pick(best, value_of(best, weights[gi], style, None, round_no, avoid)))
        return picks

    cap = max(budget, 0) // PRICE_STEP
    NEG = float("-inf")
    # best[b] = best value using groups so far with total cost exactly b steps; keep choices to rebuild
    best = [NEG] * (cap + 1)
    best[0] = 0.0
    choice: list[list[int | None]] = []
    for gi, g in enumerate(groups):
        new = best[:]                                  # option: take nothing from this group
        took: list[int | None] = [None] * (cap + 1)
        for ci, c in enumerate(g):
            cost = math.ceil(c.price_amd / PRICE_STEP)
            if cost > cap:
                continue
            val = value_of(c, weights[gi], style, budget, round_no, avoid)
            for b in range(cap, cost - 1, -1):
                if best[b - cost] != NEG and best[b - cost] + val > new[b]:
                    new[b] = best[b - cost] + val
                    took[b] = ci
        choice.append(took)
        best = new
    # rebuild from the best end state
    b = max(range(cap + 1), key=lambda i: best[i])
    picks: list[Pick] = []
    for gi in range(len(groups) - 1, -1, -1):
        ci = choice[gi][b]
        if ci is not None:
            c = groups[gi][ci]
            picks.append(Pick(c, value_of(c, weights[gi], style, budget, round_no, avoid)))
            b -= math.ceil(c.price_amd / PRICE_STEP)
    return list(reversed(picks))


# Laying out: a real living-room arrangement, worked out in metres on the floor and then
# projected into the photo with the same camera model as the renderer.
#   main piece (sofa, bed...) at the back, facing the camera;
#   table centred in front of it, with a 45 cm walking gap;
#   armchair beside it, a little nearer, turned towards the room;
#   pouf or stool beside the table.
# Variants move the group left/right and the armchair to the other side, so each new set looks different.
WALK_GAP_M = 0.45
SIDE_GAP_M = 0.35
VARIANTS = [(0.0, -1), (0.0, 1), (-0.35, 1), (0.35, -1)]      # (shift of the group in m, armchair side)


def _role(c: Candidate, index: int) -> str:
    cat = c.category or ""
    if index == 0:
        return "main"
    if "table" in cat:
        return "table"
    if any(w in cat for w in ("arm", "chair", "pouf", "stool")):
        return "seat" if "arm" in cat or "chair" in cat else "pouf"
    return "side"


def layout(cam: RoomCamera, width_px: int, height_px: int, picks: list[Pick],
           variant: int = 0, free=None, furniture=None) -> list[tuple[Pick, float, float, bool]]:
    """A spot (x, y = middle of the front edge on the floor, in photo pixels) and a flip for each pick.
    With `free` (where the photo shows free floor) the room is taken into account (layout_in_room);
    without it, the arrangement is worked out from the camera alone."""
    if not picks:
        return []
    if free is not None:
        placed = layout_in_room(cam, width_px, height_px, picks, variant, free, furniture)
        if placed:
            return placed
    f, hc, yh, cx = cam.focal_px, cam.camera_height_m, cam.horizon_y, width_px / 2
    z_near = f * hc / max(height_px - yh, 1)            # floor distance at the bottom edge of the photo
    shift, side = VARIANTS[variant % len(VARIANTS)]
    roles = [_role(p.candidate, i) for i, p in enumerate(picks)]
    main = picks[0].candidate
    table = next((p.candidate for p, r in zip(picks, roles) if r == "table"), None)

    # How far back the main piece must stand so that everything in front of it is still visible
    # and it is not wider than 75% of the photo.
    needed_in_front = (WALK_GAP_M + table.depth_m) if table else 0.6
    z_main = max(z_near + 0.35 + needed_in_front, f * main.width_m / (0.75 * width_px), 2.0)

    def arrange(z_main: float) -> list[tuple[Pick, float, float, bool]]:
        """Floor positions in metres (X across, Z away from the camera) around the main piece."""
        out = []
        for (p, r) in zip(picks, roles):
            c = p.candidate
            if r == "main":
                X, Z, flip = shift, z_main, False
            elif r == "table":
                X, Z, flip = shift, z_main - WALK_GAP_M - c.depth_m, False
            elif r == "seat":
                X = shift + side * (main.width_m / 2 + SIDE_GAP_M + c.width_m / 2)
                Z, flip = z_main - 0.25, side < 0          # turned towards the middle of the room
            elif r == "pouf":
                ref = table or main
                X = shift - side * (ref.width_m / 2 + SIDE_GAP_M + c.width_m / 2)
                Z, flip = (z_main - WALK_GAP_M - ref.depth_m) if table else z_main - 0.6, False
            else:                                            # anything else: on the other side, further back
                X = shift - side * (main.width_m / 2 + SIDE_GAP_M + c.width_m / 2)
                Z, flip = z_main + 0.3, False
            out.append((p, X, max(Z, z_near + 0.2), flip))
        return out

    def width_m(c: Candidate, Z: float) -> float:
        y = yh + f * hc / Z
        w = target_box(cam, Product(c.name, c.width_m, c.depth_m, c.height_m, c.yaw_deg), y)["width_px"]
        return w * Z / f

    # The whole group must fit in the photo. Move it sideways if that is enough; otherwise step the
    # group back (it gets smaller in the photo) instead of squeezing single pieces into each other.
    margin = 6
    for _ in range(40):
        placed = arrange(z_main)
        lo = max(-(cx - margin) * Z / f - X + width_m(p.candidate, Z) / 2 for p, X, Z, _ in placed)
        hi = min((cx - margin) * Z / f - X - width_m(p.candidate, Z) / 2 for p, X, Z, _ in placed)
        if lo <= hi:
            move = min(max(0.0, lo), hi)                 # as little sideways movement as possible
            placed = [(p, X + move, Z, fl) for p, X, Z, fl in placed]
            break
        z_main += 0.25

    spots = []
    for p, X, Z, flip in placed:
        c = p.candidate
        x, y = cx + f * X / Z, yh + f * hc / Z
        w = target_box(cam, Product(c.name, c.width_m, c.depth_m, c.height_m, c.yaw_deg), y)["width_px"]
        x = min(max(x, w / 2 + 4), width_px - w / 2 - 4)  # last resort only: keep it in the photo
        spots.append((p, round(x, 1), round(min(y, height_px - 1), 1), flip))
    return spots


# Heights a piece of this kind really has. "Furnish it for me" skips a piece outside them: its size
# on the store page is probably read wrong (or it is not what its category says), and a wrong size
# looks worse in the photo than leaving it out. The user can still pick it by hand.
PLAUSIBLE_HEIGHT_M = {"coffee-tables": (0.25, 0.60), "stools-poufs": (0.20, 0.60), "tv-units": (0.25, 0.90)}


# ----------------------------------------------------------------------------- seeing the room

GRID = 4                     # the floor map is checked at 1/4 of the photo size: fast and precise enough
MIN_FREE = 0.88              # share of a piece's floor footprint that must be visible free floor


def _footprint(cam: RoomCamera, cx: float, c: Candidate, X: float, Z: float) -> np.ndarray:
    """The floor area a piece covers, as a polygon in photo pixels (front edge at depth Z)."""
    f, hc, yh = cam.focal_px, cam.camera_height_m, cam.horizon_y
    yaw = math.radians(c.yaw_deg)
    across = c.width_m * math.cos(yaw) + c.depth_m * math.sin(yaw)
    into = c.width_m * math.sin(yaw) + c.depth_m * math.cos(yaw)
    pts = [(X - across / 2, Z), (X + across / 2, Z), (X + across / 2, Z + into), (X - across / 2, Z + into)]
    return np.array([(cx + f * px / pz, yh + f * hc / pz) for px, pz in pts], np.float32)


def layout_in_room(cam: RoomCamera, width_px: int, height_px: int, picks: list[Pick], variant: int,
                   free: np.ndarray, furniture: np.ndarray | None = None) -> list[tuple[Pick, float, float, bool]]:
    """Place the set where the photo shows free floor: the main piece as far back as the floor
    goes (against the wall, centred on the free floor), the others around it only where there is
    room. Nothing is put on top of the room's own furniture, through a wall or outside the photo.
    A piece with no room is left out rather than squeezed in."""
    f, hc, yh, cx = cam.focal_px, cam.camera_height_m, cam.horizon_y, width_px / 2
    small = cv2.resize(free.astype(np.uint8), (max(1, width_px // GRID), max(1, height_px // GRID)),
                       interpolation=cv2.INTER_NEAREST)
    occupied = np.zeros_like(small)
    obst = None
    if furniture is not None:
        obst = cv2.resize(furniture.astype(np.uint8), small.shape[::-1], interpolation=cv2.INTER_NEAREST)
    # How far back this room's floor goes: walking up the photo from the bottom, stop where the free
    # floor suddenly gets much narrower than it was nearer the camera: that is a doorway to the next
    # room, or a gap between furniture already there, not a place for a sofa.
    counts = small.sum(axis=1)
    if counts.max() == 0:
        return []
    widest, far_row = 0, None
    for r in range(len(counts) - 1, -1, -1):
        if r * GRID <= yh:
            break
        widest = max(widest, counts[r])
        if counts[r] >= 0.35 * widest and counts[r] > 0:
            far_row = r
        elif widest > 0:
            break
    if far_row is None:
        return []
    y_far = max(far_row * GRID, yh + 2)                     # the farthest floor of this room
    z_near = f * hc / max(height_px - yh, 1)
    z_far = f * hc / max(y_far - yh, 1)

    def box(c: Candidate, x: float, y: float) -> tuple[float, float, float, float]:
        b = target_box(cam, Product(c.name, c.width_m, c.depth_m, c.height_m, c.yaw_deg), y)
        return x - b["width_px"] / 2, y - b["height_px"], x + b["width_px"] / 2, y

    def fits(c: Candidate, X: float, Z: float) -> bool:
        yaw = math.radians(c.yaw_deg)
        into = c.width_m * math.sin(yaw) + c.depth_m * math.cos(yaw)
        if Z <= z_near * 0.98 or Z + into > z_far:         # the back too must be on this room's floor
            return False
        x, y = cx + f * X / Z, yh + f * hc / Z
        x0, y0, x1, y1 = box(c, x, y)
        if x0 < 2 or x1 > width_px - 2 or y1 > height_px - 1:
            return False
        poly = _footprint(cam, cx, c, X, Z) / GRID
        m = np.zeros_like(small)
        cv2.fillConvexPoly(m, np.round(poly).astype(np.int32), 1)
        area = int(m.sum())
        if area == 0 or (small[m > 0].mean() < MIN_FREE) or occupied[m > 0].any():
            return False
        if obst is not None:                                 # the room's own furniture in FRONT of it
            gx0, gx1 = int(max(0, x0 // GRID)), int(min(small.shape[1], x1 // GRID + 1))
            gy0, gy1 = int(max(0, y0 // GRID)), int(min(small.shape[0], y1 // GRID))
            region = obst[gy0:gy1, gx0:gx1]
            if region.size:
                in_front = obst[int(min(y1 // GRID + 1, small.shape[0] - 1)):, gx0:gx1].any(axis=0) & region.any(axis=0)
                if in_front.mean() > 0.15:
                    return False
        return True

    def take(c: Candidate, X: float, Z: float) -> None:
        poly = _footprint(cam, cx, c, X, Z) / GRID
        cv2.fillConvexPoly(occupied, np.round(poly).astype(np.int32), 1)

    def spot(p: Pick, X: float, Z: float, flip: bool):
        x, y = cx + f * X / Z, yh + f * hc / Z
        return (p, round(x, 1), round(min(y, height_px - 1), 1), flip)

    roles = [_role(p.candidate, i) for i, p in enumerate(picks)]
    main = picks[0].candidate
    table_pick = next((p for p, r in zip(picks, roles) if r == "table"), None)
    table = table_pick.candidate if table_pick else None

    # Where can the main piece stand? Every free spot, best first: far back (against the wall),
    # near the middle of the free floor at that depth, with room for the table in front of it.
    options = []
    Z = z_far
    while Z > z_near:
        y = yh + f * hc / Z
        row = small[min(int(y // GRID), small.shape[0] - 1)]
        cols = np.where(row > 0)[0]
        if len(cols):
            mid_X = ((cols.mean() * GRID + GRID / 2) - cx) * Z / f
            half = (width_px / 2) * Z / f
            for X in np.arange(-half, half, 0.1):
                if fits(main, X, Z):
                    with_table = table is not None and fits(table, X, Z - WALK_GAP_M - table.depth_m)
                    options.append((Z - 0.6 * abs(X - mid_X) + (0.8 if with_table else 0.0), X, Z))
        Z -= 0.1
    if not options:
        return []
    options.sort(reverse=True)
    chosen = []                                              # distinct alternatives for "another set"
    for o in options:
        if all(abs(o[1] - c[1]) > 0.6 or abs(o[2] - c[2]) > 0.6 for c in chosen):
            chosen.append(o)
        if len(chosen) == 4:
            break
    _, Xm, Zm = chosen[variant % len(chosen)]
    _, side = VARIANTS[variant % len(VARIANTS)]

    out = [spot(picks[0], Xm, Zm, False)]
    take(main, Xm, Zm)
    for p, r in list(zip(picks, roles))[1:]:
        c = p.candidate
        tries = []
        if r == "table":
            tries = [(Xm, Zm - WALK_GAP_M - c.depth_m - dz, False) for dz in (0, 0.15, 0.3)]
        elif r == "seat":
            for sd in (side, -side):
                X = Xm + sd * (main.width_m / 2 + SIDE_GAP_M + c.width_m / 2)
                tries += [(X, Zm - dz, sd < 0) for dz in (0.25, 0.5, 0.0, 0.8)]
        elif r == "pouf":
            ref_X, ref_Z, ref_w = (Xm, Zm - WALK_GAP_M - table.depth_m, table.width_m) if table else (Xm, Zm - 0.6, main.width_m)
            for sd in (-side, side):
                tries += [(ref_X + sd * (ref_w / 2 + SIDE_GAP_M + c.width_m / 2), ref_Z - dz, False) for dz in (0, 0.3)]
        else:
            for sd in (-side, side):
                tries += [(Xm + sd * (main.width_m / 2 + SIDE_GAP_M + c.width_m / 2), Zm + dz, False) for dz in (0.3, 0.0)]
        for X, Z, flip in tries:
            if fits(c, X, Z):
                out.append(spot(p, X, Z, flip))
                take(c, X, Z)
                break
    return out


def plausible(c: Candidate) -> bool:
    lo, hi = PLAUSIBLE_HEIGHT_M.get(c.category, (0.0, 99.0))
    return lo <= c.height_m <= hi


def fits_room(c: Candidate, room_long_cm: float | None) -> bool:
    """Conservative check: the piece must leave some of the room's longest wall free."""
    if not room_long_cm:
        return True
    return c.width_m <= room_long_cm / 100 - WALL_MARGIN_M
