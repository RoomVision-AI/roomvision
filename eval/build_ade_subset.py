"""
Build the RoomVision evaluation subset from ADE20K (SceneParsing / ADEChallengeData2016).

What it does:
  1. Reads objectInfo150.csv to find the class number of wall, floor, sofa, etc.
     (so no class numbers are hard-coded).
  2. Reads sceneCategories.txt to find living rooms and bedrooms.
  3. Copies those images + their label masks into <out>/{train,val}/.
  4. Writes manifest.csv with, per image: size and how much of it is wall / floor / furniture.
  5. Prints a short summary so you can check the subset makes sense.

Expected input layout (the ADEChallengeData2016 download):
  ADEChallengeData2016/
    objectInfo150.csv
    sceneCategories.txt                 lines like: "ADE_val_00000001 abbey"
    images/training/*.jpg      images/validation/*.jpg
    annotations/training/*.png annotations/validation/*.png  (pixel value = class number, 0 = unlabeled)

Usage (Windows, inside the activated virtual environment):
  python build_ade_subset.py --ade ADEChallengeData2016 --out data\\ade_rooms
"""

import argparse
import csv
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

# Scene types we keep (names exactly as they appear in sceneCategories.txt).
SCENES = {"living_room", "bedroom"}

# Our name -> the names that class may have in objectInfo150 (lower case).
# Example names in that file: "sofa;couch;lounge", "coffee table;cocktail table".
WANTED = {
    "wall": ["wall"],
    "floor": ["floor", "flooring"],
    "sky": ["sky"],
    "ceiling": ["ceiling"],
    "bed": ["bed", "beds"],
    "windowpane": ["windowpane", "window"],
    "cabinet": ["cabinet"],
    "door": ["door"],
    "table": ["table"],
    "curtain": ["curtain", "drape"],
    "chair": ["chair"],
    "sofa": ["sofa", "couch"],
    "shelf": ["shelf"],
    "rug": ["rug", "carpet"],
    "armchair": ["armchair"],
    "wardrobe": ["wardrobe", "closet"],
    "lamp": ["lamp"],
    "coffee_table": ["coffee table", "coffee", "cocktail table"],
}
FURNITURE = ["bed", "cabinet", "table", "chair", "sofa", "shelf", "armchair", "wardrobe", "coffee_table"]

SPLITS = {"training": "train", "validation": "val"}


def find_object_info(ade: Path) -> Path:
    """The zip ships objectInfo150.txt (tab-separated); the GitHub repo has objectInfo150.csv."""
    for name in ["objectInfo150.txt", "objectInfo150.csv"]:
        if (ade / name).exists():
            return ade / name
    sys.exit(f"Neither objectInfo150.txt nor objectInfo150.csv found in {ade}")


def read_class_names(info_path: Path) -> list[tuple[int, list[str]]]:
    """Return [(class number, [synonyms...]), ...] from objectInfo150.txt or .csv.

    Each line is: Idx, Ratio, Train, Val, Name. The separator may be a tab, a comma or
    spaces, and the Name may look like "sofa;couch;lounge" or "sofa, couch, lounge".
    """
    classes = []
    lines = info_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    for line in lines[1:]:  # skip the header line
        line = line.strip()
        if not line:
            continue
        if "\t" in line:
            parts = line.split("\t")
            idx, name = parts[0], parts[-1]
        elif info_path.suffix == ".csv":
            parts = next(csv.reader([line]))
            idx, name = parts[0], parts[-1]
        else:
            parts = line.split()
            idx, name = parts[0], " ".join(parts[4:])
        try:
            number = int(idx)
        except ValueError:
            continue
        synonyms = [s.strip().lower() for s in re.split(r"[;,]", name) if s.strip()]
        classes.append((number, synonyms))
    return classes


def load_class_ids(info_path: Path) -> dict[str, int]:
    """Map each of our names (WANTED) to its ADE20K class number."""
    classes = read_class_names(info_path)
    ids = {}
    missing = []
    for ours, candidates in WANTED.items():
        found = None
        # 1st choice: a class whose FIRST synonym is one of our candidates.
        for number, synonyms in classes:
            if synonyms and synonyms[0] in candidates:
                found = number
                break
        # 2nd choice: a class that lists one of our candidates anywhere.
        if found is None:
            for number, synonyms in classes:
                if any(c in synonyms for c in candidates):
                    found = number
                    break
        if found is None:
            missing.append(ours)
        else:
            ids[ours] = found
    if missing:
        print(f"Could not find these classes in {info_path.name}: {missing}")
        print("First lines of that file, so we can see its format:")
        for line in info_path.read_text(encoding="utf-8", errors="ignore").splitlines()[:6]:
            print("   ", repr(line))
        sys.exit(1)
    return ids


def read_scene_categories(path: Path) -> dict[str, str]:
    scenes = {}
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.split()
        if len(parts) == 2:
            scenes[parts[0]] = parts[1]
    return scenes


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ade", required=True, type=Path, help="path to ADEChallengeData2016")
    ap.add_argument("--out", default=Path("data/ade_rooms"), type=Path)
    args = ap.parse_args()

    for needed in ["images", "annotations"]:
        if not (args.ade / needed).exists():
            sys.exit(f"Not found: {args.ade / needed}  (is --ade pointing at the folder that holds images/ and annotations/?)")

    class_ids = load_class_ids(find_object_info(args.ade))
    print("Class numbers used:", ", ".join(f"{k}={v}" for k, v in class_ids.items()))

    scene_file = args.ade / "sceneCategories.txt"
    if scene_file.exists():
        scenes = read_scene_categories(scene_file)
        print("Selecting by scene label (sceneCategories.txt).")
    else:
        scenes = None
        print("sceneCategories.txt not found: selecting rooms by their content instead "
              "(wall + floor visible, a sofa/armchair/bed present, no sky).")
    rows = []
    counts = Counter()

    for src_split, dst_split in SPLITS.items():
        img_dir = args.ade / "images" / src_split
        ann_dir = args.ade / "annotations" / src_split
        out_img = args.out / dst_split / "images"
        out_ann = args.out / dst_split / "annotations"
        out_img.mkdir(parents=True, exist_ok=True)
        out_ann.mkdir(parents=True, exist_ok=True)

        for img_path in sorted(img_dir.glob("*.jpg")):
            name = img_path.stem
            if scenes is not None:
                scene = scenes.get(name)
                if scene not in SCENES:
                    continue
            ann_path = ann_dir / f"{name}.png"
            if not ann_path.exists():
                continue

            mask = np.array(Image.open(ann_path))
            total = mask.size
            share = {c: float((mask == i).sum()) / total for c, i in class_ids.items()}
            furniture_share = sum(share[c] for c in FURNITURE)

            if scenes is None:
                # Content-based selection: an indoor room with a visible wall and floor
                # and at least one piece of seating or a bed.
                indoor = share["sky"] < 0.01
                has_seat_or_bed = share["sofa"] > 0.02 or share["armchair"] > 0.02 or share["bed"] > 0.02
                if not (indoor and share["wall"] >= 0.05 and share["floor"] >= 0.05 and has_seat_or_bed):
                    continue
                scene = "bedroom" if share["bed"] > 0.02 else "living_room"

            shutil.copy2(img_path, out_img / img_path.name)
            shutil.copy2(ann_path, out_ann / ann_path.name)

            h, w = mask.shape
            rows.append({
                "name": name,
                "split": dst_split,
                "scene": scene,
                "width": w,
                "height": h,
                "wall": round(share["wall"], 3),
                "floor": round(share["floor"], 3),
                "furniture": round(furniture_share, 3),
                "has_sofa": share["sofa"] > 0,
                "has_bed": share["bed"] > 0,
            })
            counts[(dst_split, scene)] += 1

    if not rows:
        sys.exit("No living rooms or bedrooms found. Check sceneCategories.txt and the image folders.")

    manifest = args.out / "manifest.csv"
    with manifest.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} images to {args.out}")
    for (split, scene), n in sorted(counts.items()):
        print(f"  {split:5s} {scene:12s} {n}")
    usable = [r for r in rows if r["floor"] >= 0.10 and r["wall"] >= 0.10]
    print(f"Images with at least 10% wall and 10% floor visible: {len(usable)}")
    print(f"Manifest: {manifest}")


if __name__ == "__main__":
    main()
