"""'Furnish it for me': the choice (multiple-choice knapsack) and the layout. No database needed."""
import itertools

from app.planner import Candidate, choose, fits_room, layout
from render.placement import RoomCamera, target_box, Product


def cand(pid, cat, price, w=1.0, styles=()):
    return Candidate(pid, pid, cat, price, w, 0.8, 0.8, 20.0, tuple(styles))


SOFAS = [cand("sofa-cheap", "sofa", 150_000), cand("sofa-mid", "sofa", 300_000), cand("sofa-lux", "sofa", 900_000, 2.4)]
CHAIRS = [cand("chair-a", "armchair", 80_000), cand("chair-b", "armchair", 200_000)]
TABLES = [cand("table-a", "coffee", 40_000), cand("table-b", "coffee", 120_000)]


def brute_force(groups, budget, style=None):
    """Every combination (one or none per group) - to check the dynamic programme is exact."""
    from app.planner import value_of, CATEGORY_WEIGHTS
    best, best_set = -1.0, None
    for combo in itertools.product(*[[None] + g for g in groups]):
        chosen = [(gi, c) for gi, c in enumerate(combo) if c]
        if sum(c.price_amd for _, c in chosen) > budget:
            continue
        v = sum(value_of(c, CATEGORY_WEIGHTS[gi], style, budget, 0) for gi, c in chosen)
        if v > best + 1e-9:
            best, best_set = v, {c.product_id for _, c in chosen}
    return best_set


def test_stays_within_budget_and_one_per_category():
    for budget in (100_000, 250_000, 400_000, 700_000, 2_000_000):
        picks = choose([SOFAS, CHAIRS, TABLES], budget)
        assert sum(p.candidate.price_amd for p in picks) <= budget
        cats = [p.candidate.category for p in picks]
        assert len(cats) == len(set(cats))


def test_dynamic_programme_matches_brute_force():
    for budget in (100_000, 250_000, 400_000, 700_000, 1_300_000):
        got = {p.candidate.product_id for p in choose([SOFAS, CHAIRS, TABLES], budget)}
        assert got == brute_force([SOFAS, CHAIRS, TABLES], budget), budget


def test_most_important_category_first_when_money_is_short():
    picks = choose([SOFAS, CHAIRS, TABLES], 160_000)
    assert [p.candidate.product_id for p in picks] == ["sofa-cheap"]


def test_prefers_the_chosen_style():
    sofas = [cand("plain", "sofa", 300_000), cand("scandi", "sofa", 300_000, styles=("scandinavian",))]
    assert choose([sofas], 500_000, style="scandinavian")[0].candidate.product_id == "scandi"


def test_another_round_can_give_another_set_but_stays_valid():
    sets = {tuple(p.candidate.product_id for p in choose([SOFAS, CHAIRS, TABLES], 700_000, round_no=r)) for r in range(8)}
    assert len(sets) > 1
    for r in range(8):
        assert sum(p.candidate.price_amd for p in choose([SOFAS, CHAIRS, TABLES], 700_000, round_no=r)) <= 700_000


def test_without_a_budget_takes_a_mid_priced_piece():
    picks = choose([SOFAS], None)
    assert picks[0].candidate.product_id == "sofa-mid"


def test_layout_keeps_every_piece_on_the_floor_and_in_the_photo():
    cam = RoomCamera(horizon_y=450, camera_height_m=1.4, focal_px=900)
    picks = choose([SOFAS, CHAIRS, TABLES], 2_000_000)
    for variant in range(4):
      for pick, x, y, _flip in layout(cam, 1200, 900, picks, variant):
        c = pick.candidate
        box = target_box(cam, Product(c.name, c.width_m, c.depth_m, c.height_m, c.yaw_deg), y)
        assert cam.horizon_y < y <= 900
        assert x - box["width_px"] / 2 >= 0 and x + box["width_px"] / 2 <= 1200


def test_fit_check_uses_the_long_wall():
    assert fits_room(cand("s", "sofa", 1, w=2.4), 300)
    assert not fits_room(cand("s", "sofa", 1, w=2.4), 250)
    assert fits_room(cand("s", "sofa", 1, w=9.0), None)


def test_another_set_changes_something_when_there_is_a_choice():
    first = choose([SOFAS, CHAIRS, TABLES], 700_000)
    again = choose([SOFAS, CHAIRS, TABLES], 700_000, round_no=1, avoid=frozenset(p.candidate.product_id for p in first))
    assert {p.candidate.product_id for p in again} != {p.candidate.product_id for p in first}


def test_remembering_every_earlier_suggestion_walks_through_the_catalogue():
    sofas = [cand(f"sofa-{i}", "sofa", 200_000 + i * 10_000) for i in range(6)]
    seen, firsts = set(), []
    for r in range(6):
        pick = choose([sofas], 2_000_000, round_no=r, avoid=frozenset(seen))[0].candidate.product_id
        firsts.append(pick); seen.add(pick)
    assert len(set(firsts)) == 6          # six taps, six different sofas


def test_layout_is_a_living_room_arrangement():
    cam = RoomCamera(horizon_y=450, camera_height_m=1.4, focal_px=900)
    sofa, chair, table = cand("sofa", "sofa", 300_000, w=2.1), cand("chair", "armchairs", 100_000, w=0.8), cand("table", "coffee-tables", 50_000, w=1.2)
    from app.planner import Pick
    for variant in range(4):
        spots = {p.candidate.product_id: (x, y, flip) for p, x, y, flip in layout(cam, 1200, 900, [Pick(sofa, 1), Pick(chair, 1), Pick(table, 1)], variant)}
        sx, sy, _ = spots["sofa"]; tx, ty, _ = spots["table"]; cx_, cy_, _ = spots["chair"]
        assert ty > sy                       # the table is in front of the sofa (lower in the photo = nearer)
        assert abs(tx - sx) < 60             # and centred on it
        assert abs(cx_ - sx) > 150           # the armchair stands beside the sofa
        assert sy > cam.horizon_y and ty <= 900


def test_pieces_never_squeezed_into_each_other_on_a_narrow_phone_photo():
    """Portrait phone photo: the group steps back to fit instead of pushing the armchair into the sofa."""
    from app.planner import Pick
    W, H = 1080, 1440
    cam = RoomCamera(horizon_y=620, camera_height_m=1.4, focal_px=1150)
    sofa, chair = cand("sofa", "sofa", 300_000, w=2.4), cand("chair", "armchairs", 100_000, w=0.9)
    table = cand("table", "coffee-tables", 50_000, w=1.2)
    for variant in range(4):
        placed = layout(cam, W, H, [Pick(sofa, 1), Pick(chair, 1), Pick(table, 1)], variant)
        metres = {}
        for p, x, y, _ in placed:
            Z = cam.focal_px * cam.camera_height_m / (y - cam.horizon_y)
            metres[p.candidate.product_id] = ((x - W / 2) * Z / cam.focal_px, Z)
            box = target_box(cam, Product(p.candidate.name, p.candidate.width_m, p.candidate.depth_m,
                                          p.candidate.height_m, p.candidate.yaw_deg), y)
            assert box["width_px"] / 2 <= x <= W - box["width_px"] / 2
        (sX, sZ), (cX, cZ), (tX, tZ) = metres["sofa"], metres["chair"], metres["table"]
        assert abs(cX - sX) >= (sofa.width_m + chair.width_m) / 2      # side by side, not overlapping
        assert abs(tX - sX) < 0.05 and tZ < sZ                         # table centred in front


def test_furnish_skips_a_coffee_table_with_a_dining_table_height():
    from app.planner import plausible
    ok = Candidate("t1", "t1", "coffee-tables", 50_000, 1.2, 0.6, 0.45, 20.0, ())
    tall = Candidate("t2", "t2", "coffee-tables", 50_000, 1.4, 0.8, 0.76, 20.0, ())
    assert plausible(ok) and not plausible(tall) and plausible(cand("sofa", "sofa", 1))
