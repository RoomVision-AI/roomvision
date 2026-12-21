"""Look at a downloaded product photo: its size, and whether its border is (almost) white.

A white border means a studio shot on a white background: exactly what the placement code
needs, because the sofa can be cut out cleanly (see experiments/placement_test).
Room scenes and lifestyle photos have coloured borders.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

WHITE_LEVEL = 232          # same threshold as cutout_product() in the placement test
WHITE_SHARE_NEEDED = 0.85  # this share of border pixels must be near-white
BORDER = 0.04              # border strip = 4 % of the image on each side


@dataclass
class ImageInfo:
    width: int
    height: int
    white_border_share: float

    @property
    def white_background(self) -> bool:
        return self.white_border_share >= WHITE_SHARE_NEEDED


def inspect_image(path: Path) -> ImageInfo | None:
    """Returns None if the file is not a readable image (e.g. an error page saved as .jpg)."""
    try:
        with Image.open(path) as im:
            im.load()
            width, height = im.size
            small = im.convert("RGB")
    except Exception:
        return None
    small.thumbnail((256, 256))
    a = np.asarray(small)
    bh, bw = max(2, int(a.shape[0] * BORDER)), max(2, int(a.shape[1] * BORDER))
    border = np.concatenate([a[:bh].reshape(-1, 3), a[-bh:].reshape(-1, 3),
                             a[:, :bw].reshape(-1, 3), a[:, -bw:].reshape(-1, 3)])
    share = float((border >= WHITE_LEVEL).all(axis=1).mean())
    return ImageInfo(width, height, round(share, 3))
