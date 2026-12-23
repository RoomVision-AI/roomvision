"""Download the free CLIP image model once (about 90 MB), so "Snap a piece" matches by AI.

    cd backend
    python scripts/get_clip_model.py

Model: OpenAI CLIP ViT-B/32 (MIT licence), image half only, 8-bit, converted to ONNX by
Xenova (Hugging Face). It runs on a normal laptop CPU; no GPU, no paid API.
Without this file the app still works and matches by colour and shape.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np   # noqa: E402
import requests      # noqa: E402

from app import config                       # noqa: E402
from app.similar import MODEL_NAME, ClipEmbedder   # noqa: E402

URL = "https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/main/onnx/vision_model_quantized.onnx"


def main() -> None:
    target = config.DATA_DIR / "models" / MODEL_NAME
    if target.exists():
        print(f"already there: {target}")
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_suffix(".part")
        print(f"downloading {URL}\n        to {target}")
        with requests.get(URL, stream=True, timeout=60) as r:
            r.raise_for_status()
            total, done, t0 = int(r.headers.get("content-length", 0)), 0, time.time()
            with open(part, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        print(f"\r  {done >> 20} / {total >> 20} MB", end="", flush=True)
        print(f"\n  done in {time.time() - t0:.0f} s")
        if part.stat().st_size < 50 * 1024 * 1024:
            part.unlink()
            sys.exit("the download is too small to be the model; nothing was saved, try again")
        part.replace(target)

    # check that it loads and gives one vector per picture
    try:
        clip = ClipEmbedder(target)
    except ImportError:
        sys.exit("onnxruntime is missing: run  pip install onnxruntime  and run this again")
    t0 = time.time()
    v = clip.vector(np.full((300, 400, 3), 128, np.uint8))
    print(f"model works: {v.shape[0]} numbers per picture, {1000 * (time.time() - t0):.0f} ms on this CPU")
    print("Restart the backend; 'Snap a piece' now matches by AI. The first search computes the\n"
          "catalogue's vectors (about a minute), after that it is quick.")


if __name__ == "__main__":
    main()
