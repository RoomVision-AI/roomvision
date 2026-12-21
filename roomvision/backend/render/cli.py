"""Command line for the renderer. From C:\\roomvision\\backend, venv active:

  python -m render.cli cutouts                 # best cutout for every sofa + contact sheet
  python -m render.cli cutouts --redo          # make them all again
  python -m render.cli choose --sku 302901 --position 3   # use the store's photo no. 3 instead
  python -m render.cli place --sku 302901 --room C:\\photos\\living.jpg
          [--door TOP_Y BOTTOM_Y] [--door-height 2.05] [--at X Y] [--flip]
  python -m render.cli demo --count 6          # 6 catalog sofas x the 3 test rooms, one sheet
"""
from __future__ import annotations

import argparse
import os
import random
import sys

import cv2
import numpy as np
from sqlalchemy import create_engine, text

from render.calibration import calibrate, load_room_photo
from render.cutouts import DEFAULT_PITCH_DEG, STORE_PITCH_DEG, build_cutouts, contact_sheet, evaluate
from render.paths import BACKEND_DIR, DATA_DIR, OUTPUT_DIR
from render.placement import Product, RoomCamera, place

RETAILER = "Vega"
TEST_ROOMS_DIR = BACKEND_DIR.parent / "experiments" / "placement_test" / "input"
# the 3 ADE20K test rooms, calibrated by hand in the placement test
TEST_ROOMS = {
    "room_1517": dict(horizon_y=247, reference=(328, 256, 0.85), focal_px=430, spot=(330, 460)),
    "room_11467": dict(horizon_y=135, reference=(312, 210, 0.90), focal_px=580, spot=(450, 450)),
    "room_11443": dict(horizon_y=255, reference=(352, 282, 0.80), focal_px=615, spot=(310, 475)),
}


def engine():
    return create_engine(os.environ["DATABASE_URL"])


def load_product(eng, sku: str) -> tuple[Product, np.ndarray, dict]:
    with eng.connect() as conn:
        r = conn.execute(text("""
            SELECT p.name, p.width_cm, p.depth_cm, p.height_cm, i.cutout_path, i.camera_yaw_deg,
                   cp.price_amd
            FROM products p
            LEFT JOIN product_images i ON i.product_id = p.id AND i.cutout_path IS NOT NULL
            LEFT JOIN product_current_price cp ON cp.product_id = p.id
            WHERE p.external_id = :s"""), {"s": sku}).mappings().first()
    if r is None:
        raise SystemExit(f"No product with store number {sku}.")
    if not (r["width_cm"] and r["depth_cm"] and r["height_cm"]):
        raise SystemExit(f"{sku} has no size yet, so it cannot be placed at true scale.")
    if not r["cutout_path"]:
        raise SystemExit(f"{sku} has no cutout yet: run 'python -m render.cli cutouts'.")
    cut = cv2.imread(str(DATA_DIR / r["cutout_path"]), cv2.IMREAD_UNCHANGED)
    yaw = float(r["camera_yaw_deg"]) if r["camera_yaw_deg"] is not None else 20.0
    prod = Product(r["name"], float(r["width_cm"]) / 100, float(r["depth_cm"]) / 100,
                   float(r["height_cm"]) / 100, yaw)
    return prod, cut, dict(r)


def cmd_cutouts(args):
    eng = engine()
    results = build_cutouts(eng, DATA_DIR, RETAILER, redo=args.redo, only_sku=args.sku)
    if not results:
        print("Nothing to do: every product already has a cutout (use --redo to make them again).")
        return
    sheet = contact_sheet(results, DATA_DIR, DATA_DIR / "cutouts" / f"{RETAILER.lower()}_contact_sheet.jpg")
    flagged = [r for r in results if r["review"]]
    print(f"\n{len(results)} product(s), {len(flagged)} flagged for review (red frame, listed first).")
    print(f"Contact sheet: {sheet}")
    print(f"Details:       {DATA_DIR / 'cutouts' / RETAILER.lower() / 'review.csv'}")


def cmd_choose(args):
    """Use a specific gallery photo (by the store's position, 0 = first) as the cutout."""
    eng = engine()
    with eng.connect() as conn:
        r = conn.execute(text("""
            SELECT p.id AS pid, p.width_cm, p.depth_cm, p.height_cm, i.id, i.storage_path
            FROM products p JOIN product_images i ON i.product_id = p.id
            WHERE p.external_id = :s AND i.position = :pos AND i.storage_path IS NOT NULL"""),
            {"s": args.sku, "pos": args.position}).mappings().first()
    if r is None:
        raise SystemExit("That photo is not downloaded (or does not exist).")
    dims = tuple(float(v) for v in (r["width_cm"], r["depth_cm"], r["height_cm"])) if r["width_cm"] else None
    c = evaluate(cv2.imread(str(DATA_DIR / r["storage_path"])), str(r["id"]), args.position, dims,
                 STORE_PITCH_DEG.get(RETAILER.lower(), DEFAULT_PITCH_DEG))
    if c.bgra is None:
        raise SystemExit("No product could be cut out of that photo.")
    path = DATA_DIR / "cutouts" / RETAILER.lower() / f"{args.sku}.png"
    cv2.imwrite(str(path), c.bgra)
    with eng.begin() as conn:
        conn.execute(text("UPDATE product_images SET cutout_path = NULL WHERE product_id = :p"), {"p": r["pid"]})
        conn.execute(text("UPDATE product_images SET cutout_path = :c, camera_yaw_deg = :y, "
                          "view_type = 'product_white_bg' WHERE id = :i"),
                     {"c": path.relative_to(DATA_DIR).as_posix(), "y": args.yaw if args.yaw is not None else c.yaw_deg,
                      "i": r["id"]})
    yaw = args.yaw if args.yaw is not None else c.yaw_deg
    print(f"{args.sku}: now uses photo {args.position} (score {c.score}, yaw {yaw}"
          f"{' set by you' if args.yaw is not None else ' estimated'}) -> {path}")


def cmd_place(args):
    eng = engine()
    prod, cut, info = load_product(eng, args.sku)
    photo = load_room_photo(args.room)
    cal = calibrate(photo, door=tuple(args.door) if args.door else None, door_height_m=args.door_height)
    h, w = photo.bgr.shape[:2]
    cx, cy = args.at if args.at else (w / 2, h * 0.82)
    image, pinfo = place(photo.bgr, cut, cal.camera, prod, cx, cy, flip=args.flip)
    out = args.out or OUTPUT_DIR / f"{args.sku}_{os.path.splitext(os.path.basename(args.room))[0]}.jpg"
    os.makedirs(os.path.dirname(str(out)), exist_ok=True)
    cv2.imwrite(str(out), image, [cv2.IMWRITE_JPEG_QUALITY, 90])
    print(f"{info['name']}  ({prod.width_m * 100:g}x{prod.depth_m * 100:g}x{prod.height_m * 100:g} cm, "
          f"{info['price_amd']:,} AMD)")
    print(f"camera: focal {cal.camera.focal_px:.0f}px ({cal.focal_source}), height "
          f"{cal.camera.camera_height_m:.2f} m ({cal.calibration_method}), confidence {cal.confidence}")
    for n in cal.notes:
        print("  note:", n)
    print(f"sofa front is {pinfo['distance_m']:.2f} m from the camera, drawn {pinfo['width_px']:.0f}px wide")
    print(f"saved: {out}")


def cmd_demo(args):
    eng = engine()
    with eng.connect() as conn:
        skus = [r[0] for r in conn.execute(text("""
            SELECT p.external_id FROM products p JOIN product_images i ON i.product_id = p.id
            WHERE i.cutout_path IS NOT NULL AND p.width_cm IS NOT NULL AND p.is_active""")).all()]
    if not skus:
        raise SystemExit("No product has a cutout yet: run 'python -m render.cli cutouts' first.")
    random.seed(args.seed)
    skus = random.sample(skus, min(args.count, len(skus)))
    rows = []
    for room_name, cfg in TEST_ROOMS.items():
        room = cv2.imread(str(TEST_ROOMS_DIR / f"{room_name}.jpg"))
        if room is None:
            raise SystemExit(f"Missing {TEST_ROOMS_DIR / (room_name + '.jpg')} (from the placement test).")
        yb, yt, href = cfg["reference"]
        cam = RoomCamera(cfg["horizon_y"], RoomCamera.calibrate_height(cfg["horizon_y"], yb, yt, href),
                         cfg["focal_px"])
        tiles = []
        for sku in skus:
            prod, cut, info = load_product(eng, sku)
            img, _ = place(room, cut, cam, prod, *cfg["spot"])
            img = cv2.resize(img, (480, int(480 * img.shape[0] / img.shape[1])))
            cv2.rectangle(img, (0, 0), (img.shape[1], 24), (0, 0, 0), -1)
            cv2.putText(img, f"{sku}  {prod.width_m * 100:g} cm wide  {info['price_amd']:,} AMD", (6, 17),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.48, (255, 255, 255), 1, cv2.LINE_AA)
            tiles.append(img)
        hmax = max(t.shape[0] for t in tiles)
        rows.append(np.hstack([cv2.copyMakeBorder(t, 0, hmax - t.shape[0], 0, 0, cv2.BORDER_CONSTANT) for t in tiles]))
    sheet = np.vstack(rows)
    out = OUTPUT_DIR / "demo_sheet.jpg"
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), sheet, [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(f"{len(skus)} sofas x {len(TEST_ROOMS)} rooms -> {out}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m render.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cutouts"); c.add_argument("--redo", action="store_true"); c.add_argument("--sku")
    ch = sub.add_parser("choose"); ch.add_argument("--sku", required=True)
    ch.add_argument("--position", type=int, required=True); ch.add_argument("--yaw", type=float)
    p = sub.add_parser("place"); p.add_argument("--sku", required=True); p.add_argument("--room", required=True)
    p.add_argument("--door", type=float, nargs=2, metavar=("TOP_Y", "BOTTOM_Y"))
    p.add_argument("--door-height", type=float, default=2.0)
    p.add_argument("--at", type=float, nargs=2, metavar=("X", "Y"))
    p.add_argument("--flip", action="store_true"); p.add_argument("--out")
    d = sub.add_parser("demo"); d.add_argument("--count", type=int, default=6); d.add_argument("--seed", type=int, default=1)
    args = ap.parse_args(argv)
    {"cutouts": cmd_cutouts, "choose": cmd_choose, "place": cmd_place, "demo": cmd_demo}[args.cmd](args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
