"""Snap a piece you like: colour + shape matching, and the AI path with a stand-in model."""
import cv2
import numpy as np
import pytest

from app import similar


def cutout(colour, w, h, round_=False):
    """A product cutout (BGRA): one coloured shape on a transparent background."""
    img = np.zeros((h + 40, w + 40, 4), np.uint8)
    if round_:
        cv2.ellipse(img, ((w + 40) // 2, (h + 40) // 2), (w // 2, h // 2), 0, 0, 360, (*colour, 255), -1)
    else:
        cv2.rectangle(img, (20, 20), (20 + w, 20 + h), (*colour, 255), -1)
        cv2.rectangle(img, (40, 20), (w, 20 + h // 3), (*[max(c - 25, 0) for c in colour], 255), -1)
    return img


def snapshot(colour, w, h, round_=False):
    """The same kind of piece photographed in a room: floor, wall, a bit darker light."""
    img = np.full((h + 120, w + 160, 3), (205, 215, 225), np.uint8)
    img[(h + 120) * 2 // 3:] = (90, 120, 150)
    piece = cutout([int(c * 0.9) for c in colour], w, h, round_)
    a = piece[..., 3:4] / 255
    roi = img[40:40 + h + 40, 60:60 + w + 40]
    img[40:40 + h + 40, 60:60 + w + 40] = (piece[..., :3] * a + roi * (1 - a)).astype(np.uint8)
    return img[30:h + 90, 50:w + 110]          # the user's box: a little room around the piece


def test_colour_and_shape_find_the_right_piece():
    catalogue = {"grey sofa": cutout((120, 120, 125), 300, 120), "mustard sofa": cutout((40, 170, 210), 300, 120),
                 "green sofa": cutout((70, 130, 60), 300, 120), "grey pouf": cutout((120, 120, 125), 110, 90, True)}
    vec = {k: similar.colour_shape_vector(v[..., :3], v[..., 3]) for k, v in catalogue.items()}

    def best(photo):
        q = similar.colour_shape_vector(photo, similar.object_mask(photo))
        return max(vec, key=lambda k: float(vec[k] @ q))

    assert best(snapshot((40, 170, 210), 300, 120)) == "mustard sofa"
    assert best(snapshot((70, 130, 60), 300, 120)) == "green sofa"
    assert best(snapshot((120, 120, 125), 110, 90, True)) == "grey pouf"     # same colour, the shape decides
    assert best(snapshot((120, 120, 125), 300, 120)) == "grey sofa"


def test_shown_percent():
    assert similar.shown_percent(1.0, "colour") == 100 and similar.shown_percent(0.1, "colour") == 0
    assert similar.shown_percent(0.75, "ai") == 50


def fake_clip(path):
    """A stand-in for the CLIP file with the same input and output names: mean colour per channel."""
    onnx = pytest.importorskip("onnx")
    from onnx import TensorProto, helper
    graph = helper.make_graph(
        [helper.make_node("GlobalAveragePool", ["pixel_values"], ["pooled"]),
         helper.make_node("Flatten", ["pooled"], ["image_embeds"])], "fake_clip",
        [helper.make_tensor_value_info("pixel_values", TensorProto.FLOAT, ["n", 3, 224, 224])],
        [helper.make_tensor_value_info("image_embeds", TensorProto.FLOAT, ["n", 3])])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    path.parent.mkdir(parents=True, exist_ok=True)
    onnx.save(model, str(path))


def test_ai_way_is_used_when_the_model_file_is_there(tmp_path):
    pytest.importorskip("onnxruntime")
    m = similar.Matcher(tmp_path)
    assert m.method() == "colour"                       # no file: colour and shape

    fake_clip(tmp_path / "models" / similar.MODEL_NAME)
    m = similar.Matcher(tmp_path)
    assert m.method() == "ai"
    v = m.query_vector(np.full((90, 200, 3), (10, 200, 30), np.uint8), "ai")
    assert v.shape == (3,) and abs(np.linalg.norm(v) - 1) < 1e-5
    # CLIP's preparation: 224 x 224, normalised with CLIP's mean and spread
    px = similar.ClipEmbedder.pixels(np.full((100, 300, 3), 255, np.uint8))
    assert px.shape == (1, 3, 224, 224) and np.allclose(px[0, :, 0, 0], (1 - similar.CLIP_MEAN) / similar.CLIP_STD)


def test_a_broken_model_file_falls_back_to_colour(tmp_path):
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / similar.MODEL_NAME).write_bytes(b"not a model")
    assert similar.Matcher(tmp_path).method() == "colour"
