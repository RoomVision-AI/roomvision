"""Renderer tests: cutout scoring, angle estimate, calibration of phone photos."""
import math

import cv2
import numpy as np
import pytest
from PIL import Image

from render.calibration import DEFAULT_CAMERA_HEIGHT_M, calibrate, focal_px, load_room_photo
from render.cutouts import choose_best, estimate_yaw, evaluate


def studio_photo(w=900, h=600, box=(150, 200, 750, 470)):
    img = np.full((h, w, 3), 250, np.uint8)
    x0, y0, x1, y1 = box
    cv2.rectangle(img, (x0, y0), (x1, y1), (70, 80, 95), -1)          # the "sofa"
    cv2.rectangle(img, (x0 + 20, y0 - 60), (x1 - 20, y0), (60, 70, 85), -1)  # backrest
    return img


def test_full_photo_beats_cropped_photo():
    full = studio_photo()
    cropped = full[:, 300:].copy()
    cands = [evaluate(cropped, "cropped", 0, None), evaluate(full, "full", 1, None)]
    best = choose_best(cands)
    assert best.image_id == "full"
    assert "cropped at the photo edge" in cands[0].problems


def test_empty_white_photo_is_rejected():
    c = evaluate(np.full((400, 600, 3), 252, np.uint8), "white", 0, None)
    assert c.bgra is None and choose_best([c]) is None


def test_small_product_is_penalised():
    c = evaluate(studio_photo(box=(420, 280, 480, 320)), "tiny", 0, None)
    assert any("small" in p for p in c.problems)


@pytest.mark.parametrize("yaw_true", [0, 20, 35])
def test_yaw_estimate_recovers_the_angle(yaw_true):
    w, d, h, pitch = 210, 100, 80, 15
    t, p = math.radians(yaw_true), math.radians(pitch)
    aspect = (w * math.cos(t) + d * math.sin(t)) / (h * math.cos(p) + (w * math.sin(t) + d * math.cos(t)) * math.sin(p))
    yaw, err = estimate_yaw(aspect, w, d, h, pitch_deg=pitch)
    assert abs(yaw - yaw_true) <= 1 and err < 0.01


def _jpeg(tmp_path, size, f35=None, orientation=None):
    im = Image.new("RGB", size, (180, 170, 160))
    exif = Image.Exif()
    if f35 or orientation:
        ifd = exif.get_ifd(0x8769)
        if f35:
            ifd[0xA405] = f35
        if orientation:
            exif[0x0112] = orientation
    path = tmp_path / "room.jpg"
    im.save(path, exif=exif)
    return path


def test_focal_from_iphone_exif(tmp_path):
    photo = load_room_photo(_jpeg(tmp_path, (4032, 3024), f35=26))
    assert photo.f35_mm == 26
    f, src = focal_px(4032, 3024, photo.f35_mm)
    assert src == "exif" and abs(f - 26 / 36 * 4032) < 1


def test_portrait_photo_is_turned_upright(tmp_path):
    photo = load_room_photo(_jpeg(tmp_path, (400, 300), orientation=6))   # stored sideways
    assert photo.bgr.shape[:2] == (400, 300)                               # height 400, width 300


def test_calibrate_with_door(tmp_path):
    photo = load_room_photo(_jpeg(tmp_path, (1200, 900), f35=26))
    # eye level at row 450; a 2 m door from row 150 to row 750 -> camera at 1.0 m
    cal = calibrate(photo, door=(150, 750), door_height_m=2.0, door_confirmed=True)
    assert abs(cal.camera.camera_height_m - 1.0) < 1e-6
    assert (cal.focal_source, cal.calibration_method) == ("exif", "reference_object")
    assert cal.confidence == 0.9
    assert cal.as_db_fields()["reference_object"]["height_cm"] == 200


def test_calibrate_without_anything_is_honest(tmp_path):
    photo = load_room_photo(_jpeg(tmp_path, (1200, 900)))
    cal = calibrate(photo)
    assert cal.camera.camera_height_m == DEFAULT_CAMERA_HEIGHT_M
    assert (cal.focal_source, cal.calibration_method, cal.confidence) == ("default", "default", 0.3)
    assert len(cal.notes) == 2


def test_door_above_eye_level_is_rejected(tmp_path):
    photo = load_room_photo(_jpeg(tmp_path, (1200, 900)))
    with pytest.raises(ValueError):
        calibrate(photo, door=(100, 300))


def light_sofa_photo():
    rng = np.random.default_rng(0)
    img = np.full((600, 900, 3), 250, np.uint8)
    cv2.ellipse(img, (450, 470), (380, 40), 0, 0, 360, (222, 222, 222), -1)
    img = cv2.GaussianBlur(img, (0, 0), 12)                                   # soft studio shadow
    img[240:440, 150:750] = np.clip(rng.normal(205, 6, (200, 600, 3)), 0, 255).astype(np.uint8)
    cv2.rectangle(img, (170, 440), (190, 465), (40, 35, 30), -1)              # dark legs
    cv2.rectangle(img, (710, 440), (730, 465), (40, 35, 30), -1)
    return img


def test_light_sofa_is_kept_whole_and_shadow_removed():
    from render.placement import cutout_mask
    fg = cutout_mask(light_sofa_photo())
    assert fg[240:440, 150:750].mean() > 0.97          # the pale sofa itself
    assert fg[470:500, 100:150].mean() < 0.05          # the floor shadow beside the legs


def test_cutaway_drawing_is_rejected():
    d = np.full((600, 900, 3), 250, np.uint8)
    cv2.rectangle(d, (200, 200), (700, 450), (220, 200, 30), -1)     # cyan foam
    cv2.rectangle(d, (300, 250), (600, 400), (160, 120, 230), -1)    # pink foam
    photo = evaluate(studio_photo(), "photo", 3, None)
    drawing = evaluate(d, "drawing", 0, None)
    assert any("drawing" in p for p in drawing.problems)
    assert choose_best([drawing, photo]).image_id == "photo"


def test_corner_sofa_is_front_view_without_proportion_check():
    c = evaluate(studio_photo(), "corner", 0, (355, 275, 80), pitch_deg=15)
    assert c.yaw_deg == 0.0 and any("corner sofa" in p for p in c.problems)
    assert not any("proportions" in p for p in c.problems)


def test_angle_at_the_limit_is_penalised():
    # a tall, narrow outline for a wide sofa -> the estimate runs into the 60 deg limit
    narrow = studio_photo(box=(330, 150, 570, 470))
    c = evaluate(narrow, "x", 0, (210, 100, 80), pitch_deg=15)
    assert any("limit" in p or "proportions" in p for p in c.problems)


def test_paint_follows_the_wall_and_stops_at_a_picture():
    from render.paint import apply_paint, wall_mask
    img = np.full((400, 600, 3), (180, 190, 200), np.uint8)                # pale wall
    img[300:] = (60, 80, 110)                                               # brown floor
    cv2.rectangle(img, (250, 100), (350, 180), (40, 40, 40), -1)            # a dark picture
    img[:300, :] = np.clip(img[:300, :].astype(int) + np.linspace(-25, 25, 600)[None, :, None].astype(int), 0, 255).astype(np.uint8)  # light falls off
    m = wall_mask(img, 100, 150)
    assert (m[50:280, 20:240] > 127).mean() > 0.95                          # wall around the tap
    assert (m[50:280, 380:580] > 127).mean() > 0.9                          # same wall, other side, darker
    assert (m[110:170, 260:340] > 127).mean() < 0.05                        # picture left alone
    assert (m[320:, :] > 127).mean() < 0.01                                  # floor left alone
    out = apply_paint(img, m, "#b9c7b0")
    # the lighting gradient survives: right side stays brighter than left after painting
    assert out[150, 560].astype(int).sum() > out[150, 40].astype(int).sum()


def test_tables_and_stools_are_allowed_a_see_through_outline():
    from render.cutouts import min_solidity_for
    assert min_solidity_for("coffee-tables") < 0.4 and min_solidity_for("stools-poufs") < 0.4 and min_solidity_for("tv-units") < 0.4
    assert min_solidity_for("sofa") == 0.55 and min_solidity_for("armchairs") == 0.55 and min_solidity_for(None) == 0.55


def test_no_dark_block_between_the_legs_of_a_table():
    """A frame-legged coffee table: the floor between its legs stays visible (only a light shade),
    instead of the whole area under the top being filled with contact shadow."""
    from render.placement import contact_shadow
    alpha = np.zeros((300, 600), np.uint8)
    alpha[0:40, :] = 255                                   # the top
    for x0 in (20, 400):                                   # two frames, each with a bar on the floor
        alpha[40:300, x0:x0 + 12] = 255
        alpha[40:300, x0 + 168:x0 + 180] = 255
        alpha[288:300, x0:x0 + 180] = 255
    shade = contact_shadow((800, 1000), alpha, 200, 700, 640)
    between = shade[450:640, 420:580]                      # open floor between the two frames
    assert between.mean() > 0.75                           # at most a light shade
    assert shade[698, 300] < between.mean() - 0.15         # where a bar touches the floor it is darker
