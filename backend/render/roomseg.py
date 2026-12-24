"""Seeing the room: which pixels of the photo are free floor, walls, or furniture already there.

The labels come from SegFormer-b0 trained on ADE20K (150 classes, MIT licence, NVIDIA/Hugging
Face; 8-bit ONNX by Xenova, about 4.4 MB), run on the CPU with onnxruntime, when the file
data/models/segformer-b0-ade.onnx is present (scripts/get_models.py downloads it once).
Without it the app places furniture as before, from the camera alone.

ADE20K's own hand-made annotations use the same classes shifted by one (0 = unlabelled), which
is how the placement logic is tested without the model.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

MODEL_NAME = "segformer-b0-ade.onnx"
MODEL_URL = "https://huggingface.co/Xenova/segformer-b0-finetuned-ade-512-512/resolve/main/onnx/model_quantized.onnx"
UNKNOWN = 255

# ADE20K-150 class ids as the model outputs them (0-based)
FLOOR = {3, 28}                                   # floor, rug
FURNITURE = {7, 10, 15, 17, 19, 23, 24, 30, 31, 33, 35, 36, 39, 41, 44, 45, 49, 55, 56, 57, 62, 64,
             69, 70, 73, 75, 89, 97, 99, 110, 112, 117, 130, 141, 143, 146}
# bed, cabinet, table, plant, chair, sofa, shelf, armchair, seat, desk, wardrobe, lamp, cushion, box,
# chest of drawers, counter, fireplace, case, pool table, pillow, bookcase, coffee table, bench,
# countertop, kitchen island, swivel chair, television, ottoman, buffet, stool, basket, cradle,
# screen, crt screen, monitor, radiator

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], np.float32)


def labels_from_ade_annotation(ann: np.ndarray) -> np.ndarray:
    """ADE20K annotation PNG (1..150, 0 = unlabelled) -> model ids (0..149, 255 = unknown)."""
    out = ann.astype(np.int16) - 1
    out[ann == 0] = UNKNOWN
    return out.astype(np.uint8)


class Segmenter:
    def __init__(self, model_path: Path):
        import onnxruntime as ort
        self.session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name

    def labels(self, bgr: np.ndarray) -> np.ndarray:
        """A class id for every pixel of the photo (same size as the photo)."""
        h, w = bgr.shape[:2]
        rgb = cv2.cvtColor(cv2.resize(bgr, (512, 512), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
        x = ((rgb.astype(np.float32) / 255 - IMAGENET_MEAN) / IMAGENET_STD).transpose(2, 0, 1)[None]
        logits = self.session.run(None, {self.input: x})[0][0]            # (150, 128, 128)
        up = np.stack([cv2.resize(l, (w, h), interpolation=cv2.INTER_LINEAR) for l in logits])
        return up.argmax(0).astype(np.uint8)


def free_floor(labels: np.ndarray) -> np.ndarray:
    """True where the photo shows floor or rug: nothing stands there."""
    return np.isin(labels, list(FLOOR))


def furniture(labels: np.ndarray) -> np.ndarray:
    return np.isin(labels, list(FURNITURE))


def fetch_model(data_dir: Path, url: str = MODEL_URL) -> Path:
    import requests
    target = data_dir / "models" / MODEL_NAME
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        part.write_bytes(r.content)
    if part.stat().st_size < 2 * 1024 * 1024:
        part.unlink()
        raise RuntimeError("the download is too small to be the model")
    part.replace(target)
    return target


_segmenters: dict[Path, Segmenter | None] = {}


def segmenter(data_dir: Path) -> Segmenter | None:
    """The model if its file is there and loads; None otherwise (placement then works as before)."""
    path = data_dir / "models" / MODEL_NAME
    if path not in _segmenters or (_segmenters[path] is None and path.exists()):
        try:
            _segmenters[path] = Segmenter(path) if path.exists() else None
        except Exception as e:
            print(f"[roomseg] model not usable, placing without seeing the room: {e}")
            _segmenters[path] = None
    return _segmenters[path]
