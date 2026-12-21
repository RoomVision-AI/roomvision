"""
RoomVision AI - placement test runner.

Puts two real Armenian-market sofas into three ADE20K living rooms at true scale.

Folder layout expected next to this script:
  input/room_11467.jpg  input/room_1517.jpg  input/room_11443.jpg
  input/sofa_vega_elisa.png  input/sofa_domus_carmen.png
Results are written to output/.

Run:  python run_placement_test.py
"""
from pathlib import Path

import cv2
import numpy as np

from furniture_placement import Product, RoomCamera, cutout_product, place

IN, OUT = Path("input"), Path("output")
OUT.mkdir(exist_ok=True)

# --- Products: real dimensions from the store pages (metres) ---------------------------
# Vega HOBEL Elisa: 180 x 95 x 78 cm (W x D x H)
# Domus Carmen Simple 5: 248 x 145 x 94 cm (page does not label the order; read as W x D x H)
PRODUCTS = {
    "elisa": (Product("Vega HOBEL Elisa", 1.80, 0.95, 0.78, photo_yaw_deg=25), "sofa_vega_elisa.png"),
    "carmen": (Product("Domus Carmen Simple 5", 2.48, 1.45, 0.94, photo_yaw_deg=12), "sofa_domus_carmen.png"),
}

# --- Rooms: what the user would tap in the app -----------------------------------------
# horizon_y: row where the floor's parallel lines meet (from 2 edges, e.g. a cabinet's
#            top and bottom edge, extended until they cross)
# reference: an existing piece of furniture with an assumed height, to get camera height
#            (in the real app the user types the room's dimensions instead)
# focal_px:  assumed; ~0.55-0.85 x image width for phone / real-estate photos
# spots:     (x of the sofa's centre, y where its front legs touch the floor, flip?)
ROOMS = {
    "room_1517": dict(horizon_y=247, reference=(328, 256, 0.85), focal_px=430,
                      spots={"elisa": (330, 450, False), "carmen": (330, 470, False)}),
    "room_11467": dict(horizon_y=135, reference=(312, 210, 0.90), focal_px=580,
                       spots={"elisa": (430, 440, False), "carmen": (470, 465, False)}),
    "room_11443": dict(horizon_y=255, reference=(352, 282, 0.80), focal_px=615,
                       spots={"elisa": (300, 470, False), "carmen": (320, 480, False)}),
}


def label(img, text):
    img = img.copy()
    cv2.rectangle(img, (0, 0), (img.shape[1], 26), (0, 0, 0), -1)
    cv2.putText(img, text, (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
    return img


def main():
    cutouts = {}
    for key, (prod, fname) in PRODUCTS.items():
        cutouts[key] = cutout_product(cv2.imread(str(IN / fname)))
        cv2.imwrite(str(OUT / f"cutout_{key}.png"), cutouts[key])

    rows = []
    for room_name, cfg in ROOMS.items():
        room = cv2.imread(str(IN / f"{room_name}.jpg"))
        yb, yt, h_ref = cfg["reference"]
        cam = RoomCamera(cfg["horizon_y"],
                         RoomCamera.calibrate_height(cfg["horizon_y"], yb, yt, h_ref),
                         cfg["focal_px"])
        print(f"{room_name}: camera height {cam.camera_height_m:.2f} m")
        row = [label(room, f"{room_name} - original")]
        for key, (cx, cy, flip) in cfg["spots"].items():
            prod = PRODUCTS[key][0]
            result, info = place(room, cutouts[key], cam, prod, cx, cy, flip)
            cv2.imwrite(str(OUT / f"{room_name}_{key}.jpg"), result)
            print(f"   {prod.name:24s} {info['distance_m']:.1f} m from camera, "
                  f"{info['width_px']:.0f} x {info['height_px']:.0f} px, "
                  f"vertical stretch {info['vertical_squash']:.2f}")
            row.append(label(result, f"{prod.name}  ({info['distance_m']:.1f} m away)"))
        h = 400
        rows.append(np.hstack([cv2.resize(r, (int(r.shape[1] * h / r.shape[0]), h)) for r in row]))

    width = max(r.shape[1] for r in rows)
    sheet = np.vstack([cv2.copyMakeBorder(r, 0, 6, 0, width - r.shape[1], cv2.BORDER_CONSTANT,
                                          value=(255, 255, 255)) for r in rows])
    cv2.imwrite(str(OUT / "placement_test_sheet.jpg"), sheet, [cv2.IMWRITE_JPEG_QUALITY, 90])
    print(f"Saved {OUT / 'placement_test_sheet.jpg'}")


if __name__ == "__main__":
    main()
