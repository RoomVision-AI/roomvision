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
           variant: int = 0) -> list[tuple[Pick, float, float, bool]]:
    """A spot (x, y = middle of the front edge on the floor, in photo pixels) and a flip for each pick."""
    if not picks:
        return []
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

    spots = []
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
        Z = max(Z, z_near + 0.2)
        x, y = cx + f * X / Z, yh + f * hc / Z
        w = target_box(cam, Product(c.name, c.width_m, c.depth_m, c.height_m, c.yaw_deg), y)["width_px"]
        x = min(max(x, w / 2 + 4), width_px - w / 2 - 4)  # keep the whole piece in the photo
        spots.append((p, round(x, 1), round(min(y, height_px - 1), 1), flip))
    return spots


def fits_room(c: Candidate, room_long_cm: float | None) -> bool:
    """Conservative check: the piece must leave some of the room's longest wall free."""
    if not room_long_cm:
        return True
    return c.width_m <= room_long_cm / 100 - WALL_MARGIN_M
