"""Download the free room model once (about 4.4 MB), so "Furnish it for me" sees the room:
free floor, walls and the furniture already there.

    cd backend
    python scripts/get_room_model.py

Model: SegFormer-b0 trained on ADE20K (150 indoor/outdoor classes), 8-bit ONNX by Xenova
(Hugging Face). Runs on a normal laptop CPU. Without it, Furnish places pieces from the camera alone.
The live server downloads it by itself when it starts (RV_SEG=off turns that off).
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2           # noqa: E402
import numpy as np   # noqa: E402

from app import config                                       # noqa: E402
from render.roomseg import MODEL_URL, Segmenter, fetch_model  # noqa: E402

print(f"downloading (once) {MODEL_URL}")
path = fetch_model(config.DATA_DIR)
print(f"saved: {path} ({path.stat().st_size >> 20} MB)")
try:
    seg = Segmenter(path)
except ImportError:
    sys.exit("onnxruntime is missing: run  pip install onnxruntime  and run this again")
img = np.full((480, 640, 3), 180, np.uint8)
img[300:] = (60, 90, 140)                                     # a brown "floor"
t0 = time.time()
lab = seg.labels(img)
print(f"model works: {lab.shape[1]}x{lab.shape[0]} labels in {1000 * (time.time() - t0):.0f} ms on this CPU")
print("Restart the backend. Furnish now places pieces on free floor only.")
