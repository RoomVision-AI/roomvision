"""Room-photo calibration for real phone photos (F-10, F-15, F-17).

The placement maths needs three numbers about the camera (see placement.py):
  focal_px   lens focal length in pixels
  horizon_y  the image row at eye level
  camera_height_m  how high the phone was above the floor

Where we get them, best source first, and what we record about each:
  focal_px:   EXIF "35 mm equivalent focal length" of the photo (iPhones always write it)
              -> focal_source 'exif'; otherwise the iPhone main camera (26 mm) -> 'default'
  horizon_y:  phones are usually held level, so eye level = middle row of the photo;
              the user can move it in the app -> stored as given
  camera_height_m: from one object of known height the user marks (a door, ~2.0 m)
              -> calibration_method 'reference_object'; otherwise 1.40 m -> 'default'
Each result carries a confidence, so the planner can be careful with uncertain rooms (F-18).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from render.placement import RoomCamera

FILM_WIDTH_MM = 36.0              # a 35 mm frame is 36 mm wide along its long side
DEFAULT_F35_MM = 26.0             # iPhone main ("1x") camera
DEFAULT_CAMERA_HEIGHT_M = 1.40    # phone held at chest / eye height
DEFAULT_DOOR_HEIGHT_M = 2.00      # typical interior door; the user can change it
EXIF_F35 = 0xA405                 # FocalLengthIn35mmFilm
EXIF_IFD = 0x8769


@dataclass
class RoomPhoto:
    bgr: np.ndarray
    f35_mm: float | None          # from EXIF, if present


@dataclass
class Calibration:
    camera: RoomCamera
    focal_source: str             # exif / default
    calibration_method: str       # reference_object / default
    reference_object: dict | None
    confidence: float
    notes: list[str] = field(default_factory=list)

    def as_db_fields(self) -> dict:
        """Column values for the room_photos table."""
        return {"horizon_y": self.camera.horizon_y, "camera_height_m": self.camera.camera_height_m,
                "focal_px": self.camera.focal_px, "focal_source": self.focal_source,
                "calibration_method": self.calibration_method,
                "reference_object": self.reference_object, "calibration_confidence": self.confidence}


def load_room_photo(path) -> RoomPhoto:
    """Open a phone photo (a path or an open file) the right way up
    (iPhones store portrait photos rotated, plus a flag saying so)."""
    with Image.open(path) as im:
        f35 = im.getexif().get_ifd(EXIF_IFD).get(EXIF_F35)
        upright = ImageOps.exif_transpose(im).convert("RGB")
    bgr = cv2.cvtColor(np.asarray(upright), cv2.COLOR_RGB2BGR)
    return RoomPhoto(bgr, float(f35) if f35 else None)


def focal_px(width: int, height: int, f35_mm: float | None) -> tuple[float, str]:
    long_side = max(width, height)
    if f35_mm and 10 <= f35_mm <= 200:
        return f35_mm / FILM_WIDTH_MM * long_side, "exif"
    return DEFAULT_F35_MM / FILM_WIDTH_MM * long_side, "default"


def calibrate(photo: RoomPhoto, door: tuple[float, float] | None = None,
              door_height_m: float = DEFAULT_DOOR_HEIGHT_M, door_confirmed: bool = False,
              horizon_y: float | None = None) -> Calibration:
    """door = (top_y, bottom_y): rows of the top and the bottom of a door (or any upright
    object standing on the floor whose height is known) as the user marked them."""
    h, w = photo.bgr.shape[:2]
    f, f_source = focal_px(w, h, photo.f35_mm)
    y_h = float(horizon_y) if horizon_y is not None else h / 2.0
    notes = []
    if f_source == "default":
        notes.append("no lens data in the photo: assumed an iPhone main camera")

    if door is not None:
        top_y, bottom_y = sorted(door)
        if bottom_y <= y_h + 5:
            raise ValueError("the bottom of the door must be below eye level (lower in the photo)")
        cam_h = RoomCamera.calibrate_height(y_h, bottom_y, top_y, door_height_m)
        method, ref = "reference_object", {"type": "door", "height_cm": round(door_height_m * 100),
                                           "user_confirmed": door_confirmed,
                                           "top_y": top_y, "bottom_y": bottom_y}
        if not 0.5 <= cam_h <= 2.5:
            notes.append(f"camera height came out as {cam_h:.2f} m, which is unusual: check the door marks")
    else:
        cam_h, method, ref = DEFAULT_CAMERA_HEIGHT_M, "default", None
        notes.append("no reference object: assumed the phone was 1.40 m above the floor")

    confidence = {("exif", "reference_object"): 0.8, ("default", "reference_object"): 0.6,
                  ("exif", "default"): 0.45, ("default", "default"): 0.3}[(f_source, method)]
    if door is not None and door_confirmed:
        confidence = min(0.9, confidence + 0.1)
    return Calibration(RoomCamera(y_h, cam_h, f), f_source, method, ref, confidence, notes)
