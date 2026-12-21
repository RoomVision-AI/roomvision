"""RoomVision AI: can segmentation and inpainting run on a CPU fast enough?

For every room photo this script
  1. SEGMENTS it with SegFormer (ADE20K, 150 classes): which pixels are wall, floor,
     sofa, table ... and saves a coloured map  ->  output/<photo>_<model>_seg.jpg
  2. REMOVES the largest piece of furniture it found and lets LaMa paint the gap
     ->  output/<photo>_removed.jpg  (before | mask | after)
  3. TIMES each model twice: with all CPU cores, and limited to 2 cores (about what
     a free cloud server gives us). Results also go to output/report.json.

Run (from C:\\roomvision\\experiments\\models_test, venv active):
    pip install onnxruntime huggingface_hub opencv-python-headless numpy
    python models_test.py
The first run downloads about 300 MB of models into ./models (once).
Put your own room photos (with furniture in them!) into ./input to test those too.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import time
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

HERE = Path(__file__).resolve().parent
MODELS = HERE / "models"
OUT = HERE / "output"
INPUTS = [HERE / "input", HERE.parent / "placement_test" / "input"]

SEG_MODELS = {   # name -> (Hugging Face repo, file in the repo)
    "segformer-b0": ("Xenova/segformer-b0-finetuned-ade-512-512", "onnx/model.onnx"),
    "segformer-b2": ("Xenova/segformer-b2-finetuned-ade-512-512", "onnx/model.onnx"),
}
LAMA_MODEL = ("Carve/LaMa-ONNX", "lama_fp32.onnx")

# ADE20K class names we care about (names come from the model's own config.json)
FURNITURE = {"sofa", "armchair", "chair", "swivel chair", "table", "coffee table", "desk", "bed", "cabinet",
             "wardrobe", "chest of drawers", "ottoman", "stool", "bench", "seat", "buffet", "shelf",
             "bookcase", "television receiver", "cushion", "pillow", "kitchen island"}
STRUCTURE = {"wall", "floor", "ceiling", "windowpane", "door", "rug"}
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


# ----------------------------------------------------------------------------- models

def download(repo: str, filename: str) -> Path:
    target = MODELS / repo.replace("/", "__") / filename
    if target.exists():
        return target
    from huggingface_hub import hf_hub_download
    print(f"  downloading {repo}/{filename} ...")
    return Path(hf_hub_download(repo, filename, local_dir=MODELS / repo.replace("/", "__")))


def class_names(repo: str) -> list[str]:
    try:
        cfg = json.loads(download(repo, "config.json").read_text(encoding="utf-8"))
        id2label = cfg["id2label"]
        return [id2label[str(i)].split(",")[0].strip().lower() for i in range(len(id2label))]
    except Exception as exc:                                 # noqa: BLE001 (a test script: report and go on)
        print(f"  (no class names: {exc})")
        return [f"class {i}" for i in range(150)]


def session(path: Path, threads: int | None) -> ort.InferenceSession:
    opts = ort.SessionOptions()
    if threads:
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
    return ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])


def timed(fn, repeats: int = 3) -> tuple[object, float]:
    fn()                                                     # warm-up run, not counted
    t = time.perf_counter()
    for _ in range(repeats):
        result = fn()
    return result, (time.perf_counter() - t) / repeats * 1000


# ----------------------------------------------------------------------------- segmentation

def segment(sess: ort.InferenceSession, img_bgr: np.ndarray) -> np.ndarray:
    """Class number for every pixel (same size as the photo)."""
    h, w = img_bgr.shape[:2]
    x = cv2.resize(cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB), (512, 512), interpolation=cv2.INTER_LINEAR)
    x = ((x.astype(np.float32) / 255.0 - MEAN) / STD).transpose(2, 0, 1)[None]
    logits = sess.run(None, {sess.get_inputs()[0].name: x})[0][0]          # (150, 128, 128)
    labels = logits.argmax(axis=0).astype(np.uint8)
    return cv2.resize(labels, (w, h), interpolation=cv2.INTER_NEAREST)


def palette(n: int) -> np.ndarray:
    rng = np.random.default_rng(7)
    return rng.integers(40, 255, (n, 3), dtype=np.uint8)


def seg_picture(img: np.ndarray, labels: np.ndarray, names: list[str]) -> np.ndarray:
    pal = palette(len(names))
    overlay = cv2.addWeighted(img, 0.45, pal[labels], 0.55, 0)
    ids, counts = np.unique(labels, return_counts=True)
    top = sorted(zip(counts, ids), reverse=True)[:8]
    for k, (c, i) in enumerate(top):
        y = 24 + k * 24
        cv2.rectangle(overlay, (8, y - 16), (26, y + 2), pal[i].tolist(), -1)
        cv2.putText(overlay, f"{names[i]} {c / labels.size:.0%}", (32, y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2, cv2.LINE_AA)
    return overlay


def biggest_furniture(labels: np.ndarray, names: list[str]) -> tuple[np.ndarray, str] | None:
    """Mask of the largest connected piece of furniture, and its class name."""
    best = None
    for i, name in enumerate(names):
        if name not in FURNITURE:
            continue
        m = (labels == i).astype(np.uint8)
        if m.sum() < 0.01 * labels.size:
            continue
        n, cc, stats, _ = cv2.connectedComponentsWithStats(m)
        if n < 2:
            continue
        k = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        area = stats[k, cv2.CC_STAT_AREA]
        if best is None or area > best[0]:
            best = (area, (cc == k).astype(np.uint8), name)
    return (best[1], best[2]) if best else None


# ----------------------------------------------------------------------------- inpainting

def inpaint(sess: ort.InferenceSession, img_bgr: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Fill the masked area. LaMa works on 512 x 512, so we cut a square around the mask
    (with margin, so it sees the surroundings), fill it, and paste the filled part back."""
    h, w = img_bgr.shape[:2]
    ys, xs = np.where(mask > 0)
    cx, cy = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
    side = int(min(max(xs.max() - xs.min(), ys.max() - ys.min()) * 1.6 + 40, max(h, w)))
    x0 = int(np.clip(cx - side / 2, 0, max(0, w - side))); y0 = int(np.clip(cy - side / 2, 0, max(0, h - side)))
    x1, y1 = min(w, x0 + side), min(h, y0 + side)
    crop, mcrop = img_bgr[y0:y1, x0:x1], mask[y0:y1, x0:x1]

    inp = {}
    names = [i.name for i in sess.get_inputs()]
    image = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB), (512, 512), interpolation=cv2.INTER_AREA)
    m512 = (cv2.resize(mcrop * 255, (512, 512), interpolation=cv2.INTER_NEAREST) > 127).astype(np.float32)
    inp[names[0]] = (image.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]
    inp[names[1]] = m512[None, None]
    out = sess.run(None, inp)[0][0].transpose(1, 2, 0)
    if out.max() <= 1.5:                                     # some exports return 0..1, others 0..255
        out = out * 255.0
    filled = cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8), cv2.COLOR_RGB2BGR)
    filled = cv2.resize(filled, (x1 - x0, y1 - y0), interpolation=cv2.INTER_CUBIC)

    soft = cv2.GaussianBlur(mcrop.astype(np.float32), (0, 0), 3)[..., None]
    result = img_bgr.copy()
    result[y0:y1, x0:x1] = (crop * (1 - soft) + filled * soft).astype(np.uint8)
    return result


# ----------------------------------------------------------------------------- main

def photos() -> list[Path]:
    found = []
    for d in INPUTS:
        if d.exists():
            found += sorted(p for p in d.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    return found


def shrink(img: np.ndarray, side: int = 1600) -> np.ndarray:
    s = side / max(img.shape[:2])
    return cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else img


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seg-model", help="use this local SegFormer .onnx instead of downloading")
    ap.add_argument("--lama-model", help="use this local LaMa .onnx instead of downloading")
    ap.add_argument("--only", choices=list(SEG_MODELS), help="test only one segmentation model")
    ap.add_argument("--repeats", type=int, default=3)
    args = ap.parse_args(argv)

    OUT.mkdir(exist_ok=True)
    images = photos()
    if not images:
        raise SystemExit(f"No photos found in {INPUTS[0]} or {INPUTS[1]}")
    print(f"{len(images)} photo(s). CPU: {platform.processor() or platform.machine()}, {os.cpu_count()} cores\n")

    seg_choices = {"local": (args.seg_model, None)} if args.seg_model else \
                  {k: v for k, v in SEG_MODELS.items() if not args.only or k == args.only}
    report = {"cpu": platform.processor() or platform.machine(), "cores": os.cpu_count(), "results": []}
    segs: dict[str, tuple] = {}
    for name, (repo, file) in seg_choices.items():
        try:
            path = Path(repo) if name == "local" else download(repo, file)
            # a local model has no config of its own: take the ADE20K names from the b0 repo
            names = class_names(repo if name != "local" else SEG_MODELS["segformer-b0"][0])
            segs[name] = (path, names)
        except Exception as exc:                              # noqa: BLE001
            print(f"  {name}: could not get the model ({exc}); skipping")
    lama_path = Path(args.lama_model) if args.lama_model else download(*LAMA_MODEL)

    for photo in images:
        img = shrink(cv2.imread(str(photo)))
        print(f"== {photo.name}  ({img.shape[1]}x{img.shape[0]})")
        labels = names = None
        for name, (path, cls) in segs.items():
            for threads in (None, 2):
                sess = session(path, threads)
                labels_, ms = timed(lambda: segment(sess, img), args.repeats)
                label = "all cores" if threads is None else "2 cores"
                print(f"   {name:13} {label:9} {ms:7.0f} ms")
                report["results"].append({"photo": photo.name, "model": name, "threads": label, "ms": round(ms)})
            cv2.imwrite(str(OUT / f"{photo.stem}_{name}_seg.jpg"), seg_picture(img, labels_, cls), [cv2.IMWRITE_JPEG_QUALITY, 85])
            labels, names = labels_, cls                      # the last (largest) model's labels are used below

        found = biggest_furniture(labels, names) if labels is not None else None
        if not found:
            print("   no furniture found to remove\n")
            continue
        mask, what = found
        mask = cv2.dilate(mask, np.ones((15, 15), np.uint8))   # a little extra: edges and the shadow
        for threads in (None, 2):
            sess = session(lama_path, threads)
            result, ms = timed(lambda: inpaint(sess, img, mask), args.repeats)
            label = "all cores" if threads is None else "2 cores"
            print(f"   lama          {label:9} {ms:7.0f} ms   (removing: {what})")
            report["results"].append({"photo": photo.name, "model": "lama", "threads": label, "ms": round(ms), "removed": what})
        shown = img.copy(); shown[mask > 0] = (0.4 * shown[mask > 0] + [0, 0, 150]).astype(np.uint8)
        cv2.imwrite(str(OUT / f"{photo.stem}_removed.jpg"), np.hstack([img, shown, result]), [cv2.IMWRITE_JPEG_QUALITY, 85])
        print()

    (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Done. Pictures and report.json are in {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
