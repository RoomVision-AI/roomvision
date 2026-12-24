"""Snap a piece you like: find the most similar real products in the catalogue.

Two ways to compare pictures; the app uses the best one it has:
  * "ai"     CLIP ViT-B/32 image encoder (OpenAI, MIT licence), run on the CPU with onnxruntime.
             Used when the model file is on this computer: data/models/clip-vit-b32-vision.onnx
             (python -m scripts.get_clip_model downloads it once, about 90 MB).
  * "colour" No model needed: colour histogram + silhouette + edge directions. Good at
             "a grey sofa like this", weak at subtle style.

The user's photo is never stored: it is compared in memory and dropped.
Product vectors are computed once per cutout and cached (memory + data/similar/*.npz).
"""
from __future__ import annotations

import math
import threading
from pathlib import Path

import cv2
import numpy as np
from sqlalchemy import text

MODEL_NAME = "clip-vit-b32-vision.onnx"
MODEL_URL = "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/onnx/vision_model_quantized.onnx"
CLIP_MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
CLIP_STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)
WORK_SIDE = 320          # pictures are compared at this size: fast, and enough for colour/shape

# ----------------------------------------------------------------------------- colour + shape


def _bbox(mask: np.ndarray) -> tuple[int, int, int, int]:
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        h, w = mask.shape
        return 0, 0, w, h
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else v


def colour_shape_vector(bgr: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """A fixed-length description of the object in `bgr` where `mask` > 0.
    Blocks (each scaled so the cosine of two vectors is a weighted sum of block cosines):
      colour 0.60  HSV histogram 12 x 3 x 3, square-rooted (Hellinger)
      shape  0.25  silhouette 12 x 12 + width/height ratio
      edges  0.15  edge-direction histogram, 8 directions in 2 x 2 cells"""
    m = (mask > 0).astype(np.uint8)
    x0, y0, x1, y1 = _bbox(m)
    obj, om = bgr[y0:y1, x0:x1], m[y0:y1, x0:x1]

    hsv = cv2.cvtColor(obj, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], om, [12, 3, 3], [0, 180, 0, 256, 0, 256]).ravel()
    colour = _unit(np.sqrt(hist / max(hist.sum(), 1)))

    sil = cv2.resize(om.astype(np.float32), (12, 12), interpolation=cv2.INTER_AREA).ravel()
    aspect = math.log(max(x1 - x0, 1) / max(y1 - y0, 1))
    bumps = np.exp(-((aspect - np.linspace(-0.7, 1.4, 8)) ** 2) / (2 * 0.18 ** 2))
    shape = _unit(np.concatenate([_unit(sil), _unit(bumps)]))

    gray = cv2.cvtColor(obj, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gx, gy = cv2.Sobel(gray, cv2.CV_32F, 1, 0), cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    mag = cv2.magnitude(gx, gy) * om
    ang = (np.arctan2(gy, gx) % np.pi) / np.pi * 8          # 0..8, direction without sign
    h, w = om.shape
    cells = []
    for cy in range(2):
        for cx in range(2):
            sl = (slice(cy * h // 2, (cy + 1) * h // 2), slice(cx * w // 2, (cx + 1) * w // 2))
            cells.append(np.bincount(np.minimum(ang[sl].astype(int).ravel(), 7),
                                     weights=mag[sl].ravel(), minlength=8))
    edges = _unit(np.sqrt(np.concatenate(cells)))

    return np.concatenate([colour * math.sqrt(0.60), shape * math.sqrt(0.25), edges * math.sqrt(0.15)]).astype(np.float32)


def object_mask(bgr: np.ndarray) -> np.ndarray:
    """Separate the piece from its surroundings inside the user's box (GrabCut). If that finds
    almost nothing, use the whole box: a wrong cut is worse than none."""
    h, w = bgr.shape[:2]
    full = np.full((h, w), 255, np.uint8)
    if min(h, w) < 24:
        return full
    mask = np.zeros((h, w), np.uint8)
    pad_x, pad_y = max(2, w // 40), max(2, h // 40)
    try:
        cv2.grabCut(bgr, mask, (pad_x, pad_y, w - 2 * pad_x, h - 2 * pad_y), np.zeros((1, 65), np.float64),
                    np.zeros((1, 65), np.float64), 4, cv2.GC_INIT_WITH_RECT)
    except cv2.error:
        return full
    fg = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    return fg if fg.mean() / 255 > 0.15 else full


def _shrink(img: np.ndarray, side: int = WORK_SIDE) -> np.ndarray:
    h, w = img.shape[:2]
    s = side / max(h, w)
    return cv2.resize(img, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA) if s < 1 else img


# ----------------------------------------------------------------------------- CLIP (optional)


class ClipEmbedder:
    def __init__(self, model_path: Path):
        import onnxruntime as ort   # only needed for the AI way
        self.session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name
        outs = self.session.get_outputs()
        named = [o.name for o in outs if o.name == "image_embeds"]
        self.output = named[0] if named else next((o.name for o in outs if len(o.shape) == 2), outs[0].name)

    @staticmethod
    def pixels(rgb: np.ndarray) -> np.ndarray:
        """CLIP's own preparation: shortest side to 224 (bicubic), centre 224 x 224, normalise."""
        h, w = rgb.shape[:2]
        s = 224 / min(h, w)
        img = cv2.resize(rgb, (max(224, round(w * s)), max(224, round(h * s))), interpolation=cv2.INTER_CUBIC)
        y, x = (img.shape[0] - 224) // 2, (img.shape[1] - 224) // 2
        img = img[y:y + 224, x:x + 224].astype(np.float32) / 255
        return ((img - CLIP_MEAN) / CLIP_STD).transpose(2, 0, 1)[None]

    def vector(self, bgr: np.ndarray) -> np.ndarray:
        out = self.session.run([self.output], {self.input: self.pixels(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))})[0]
        return _unit(np.asarray(out, np.float32).reshape(-1))


def _square_on_white(bgra: np.ndarray) -> np.ndarray:
    """A cutout put on white, padded to a square, so CLIP's centre crop keeps all of it."""
    a = bgra[..., 3:4].astype(np.float32) / 255
    bgr = (bgra[..., :3].astype(np.float32) * a + 255 * (1 - a)).astype(np.uint8)
    h, w = bgr.shape[:2]
    side = max(h, w)
    out = np.full((side, side, 3), 255, np.uint8)
    out[(side - h) // 2:(side - h) // 2 + h, (side - w) // 2:(side - w) // 2 + w] = bgr
    return out


def _square_pad(bgr: np.ndarray) -> np.ndarray:
    h, w = bgr.shape[:2]
    side = max(h, w)
    return cv2.copyMakeBorder(bgr, (side - h) // 2, side - h - (side - h) // 2, (side - w) // 2,
                              side - w - (side - w) // 2, cv2.BORDER_REPLICATE)


# ----------------------------------------------------------------------------- the matcher


class Matcher:
    """Remembers product vectors; picks the AI way when its model is available."""

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.lock = threading.Lock()
        self.cache: dict[str, dict[str, tuple[float, np.ndarray]]] = {"ai": {}, "colour": {}}
        self.clip: ClipEmbedder | None = None
        self.clip_failed = False
        self.loaded_from_disk: set[str] = set()

    # which way?
    def model_path(self) -> Path:
        return self.data_dir / "models" / MODEL_NAME

    def method(self) -> str:
        # checked on every search, so a model that arrives later (server download) is picked up
        if self.clip is None and not self.clip_failed and self.model_path().exists():
            try:
                self.clip = ClipEmbedder(self.model_path())
            except Exception as e:   # missing onnxruntime or a broken file: fall back, say why
                self.clip_failed = True
                print(f"[similar] CLIP model not usable, matching by colour and shape: {e}")
        return "ai" if self.clip else "colour"

    # vectors
    def query_vector(self, bgr: np.ndarray, method: str) -> np.ndarray:
        if method == "ai":
            return self.clip.vector(_square_pad(bgr))
        small = _shrink(bgr)
        return colour_shape_vector(small, object_mask(small))

    def product_vector(self, bgra: np.ndarray, method: str) -> np.ndarray:
        if method == "ai":
            return self.clip.vector(_square_on_white(bgra))
        small = _shrink(bgra)
        return colour_shape_vector(small[..., :3], small[..., 3])

    def _disk(self, method: str) -> Path:
        return self.data_dir / "similar" / f"{method}.npz"

    def catalogue(self, rows: list[tuple[str, str]], method: str) -> tuple[list[str], np.ndarray]:
        """rows: (product_id, cutout_path). Returns ids and a matrix of unit vectors."""
        cache = self.cache[method]
        if method not in self.loaded_from_disk:
            self.loaded_from_disk.add(method)
            f = self._disk(method)
            if f.exists():
                try:
                    z = np.load(f, allow_pickle=False)
                    for p, m, v in zip(z["paths"], z["mtimes"], z["vectors"]):
                        cache[str(p)] = (float(m), v)
                except Exception:
                    pass
        ids, vecs, changed = [], [], False
        for pid, rel in rows:
            from app.storage_sync import ensure
            path = ensure(rel, self.data_dir)
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            hit = cache.get(rel)
            if hit is None or hit[0] != mtime:
                bgra = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
                if bgra is None or bgra.ndim != 3 or bgra.shape[2] != 4:
                    continue
                cache[rel] = hit = (mtime, self.product_vector(bgra, method))
                changed = True
            ids.append(pid)
            vecs.append(hit[1])
        if changed:
            f = self._disk(method)
            f.parent.mkdir(parents=True, exist_ok=True)
            keys = list(cache)
            np.savez(f, paths=np.array(keys), mtimes=np.array([cache[k][0] for k in keys]),
                     vectors=np.stack([cache[k][1] for k in keys]))
        return ids, (np.stack(vecs) if vecs else np.zeros((0, 1), np.float32))

    def find(self, conn, bgr: np.ndarray, category: str | None = None, k: int = 6) -> tuple[str, list[tuple[str, float]]]:
        rows = conn.execute(text("""
            SELECT DISTINCT ON (p.id) p.id::text, i.cutout_path
            FROM products p JOIN categories c ON c.id = p.category_id
            JOIN product_images i ON i.product_id = p.id AND i.cutout_path IS NOT NULL
            WHERE p.is_active AND c.kind = 'furniture' AND p.width_cm IS NOT NULL
              AND (CAST(:cat AS text) IS NULL OR c.slug = :cat)
            ORDER BY p.id, i.position"""), {"cat": category}).all()
        with self.lock:
            method = self.method()
            ids, mat = self.catalogue([(r[0], r[1]) for r in rows], method)
            if not ids:
                return method, []
            q = self.query_vector(bgr, method)
        sims = mat @ q
        order = np.argsort(-sims)[:k]
        return method, [(ids[i], float(sims[i])) for i in order]


def fetch_model(data_dir: Path, url: str = MODEL_URL) -> Path:
    """Download the CLIP file once into data/models (used by the laptop script and the server)."""
    import requests
    target = data_dir / "models" / MODEL_NAME
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(part, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    if part.stat().st_size < 50 * 1024 * 1024:
        part.unlink()
        raise RuntimeError("the download is too small to be the model")
    part.replace(target)
    return target


_matchers: dict[Path, Matcher] = {}


def matcher(data_dir: Path) -> Matcher:
    if data_dir not in _matchers:
        _matchers[data_dir] = Matcher(data_dir)
    return _matchers[data_dir]


def shown_percent(similarity: float, method: str) -> int:
    """Cosine similarity as a 0-100 'alike' number for the screen. For CLIP, photo-to-photo
    cosines of unrelated furniture sit near 0.5, so 0.5..1 is spread over 0..100."""
    lo = 0.5 if method == "ai" else 0.3
    return int(round(100 * min(max((similarity - lo) / (1 - lo), 0.0), 1.0)))


if __name__ == "__main__":     # python -m app.similar : compute (and cache) all product vectors now
    from app import config
    from app.deps import engine
    m = matcher(config.DATA_DIR)
    with engine().connect() as c:
        method, top = m.find(c, np.full((64, 64, 3), 128, np.uint8), k=1)
    print(f"matching by: {method}; vectors cached in {m._disk(method)}")
