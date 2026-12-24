"""Seeing the room: placement on free floor only, and the model's plumbing (with a stand-in model)."""
import numpy as np
import pytest

from app.planner import Candidate, Pick, layout, _footprint
from render.placement import RoomCamera
from render import roomseg

W, H = 800, 600
CAM = RoomCamera(horizon_y=300, camera_height_m=1.4, focal_px=580)


def room_labels():
    """A living room seen from the door: wall at the top, floor below it, an existing sofa on the
    left, and a doorway on the right through which the next room's floor shows (narrow)."""
    lab = np.zeros((H, W), np.uint8)                       # 0 = wall
    lab[380:, :] = 3                                       # floor from row 380 down (the back wall's foot)
    lab[400:470, 40:300] = 23                              # the room's own sofa
    lab[330:380, 600:650] = 3                              # floor of the next room, seen through a doorway
    return lab


def picks():
    return [Pick(Candidate("sofa", "sofa", "sofa", 1, 2.0, 0.9, 0.85, 20, ()), 1),
            Pick(Candidate("chair", "chair", "armchairs", 1, 0.85, 0.85, 0.8, 20, ()), 1),
            Pick(Candidate("table", "table", "coffee-tables", 1, 1.1, 0.6, 0.45, 0, ()), 1)]


def test_every_piece_stands_on_free_floor_never_on_furniture_or_in_the_next_room():
    lab = room_labels()
    free, furn = roomseg.free_floor(lab), roomseg.furniture(lab)
    for variant in range(4):
        spots = layout(CAM, W, H, picks(), variant, free=free, furniture=furn)
        assert spots and spots[0][0].candidate.product_id == "sofa"
        taken = np.zeros((H, W), np.uint8)
        for p, x, y, _ in spots:
            Z = CAM.focal_px * CAM.camera_height_m / (y - CAM.horizon_y)
            X = (x - W / 2) * Z / CAM.focal_px
            poly = _footprint(CAM, W / 2, p.candidate, X, Z)
            m = np.zeros((H, W), np.uint8)
            import cv2
            cv2.fillConvexPoly(m, np.round(poly).astype(np.int32), 1)
            assert free[m > 0].mean() > 0.85, p.candidate.product_id          # on free floor
            assert not furn[m > 0].any()                                         # not on the sofa
            assert (taken[m > 0] == 0).mean() > 0.97                             # not on each other
            assert y > 380                                                       # not in the next room
            taken |= m


def test_no_free_floor_means_the_old_arrangement():
    lab = np.zeros((H, W), np.uint8)                       # a photo of a wall only
    with_map = layout(CAM, W, H, picks(), 0, free=roomseg.free_floor(lab), furniture=roomseg.furniture(lab))
    assert with_map == layout(CAM, W, H, picks(), 0)


def test_ade_annotations_map_to_model_ids():
    ann = np.array([[0, 1, 4, 24]], np.uint8)              # unlabelled, wall, floor, sofa (1-based)
    assert roomseg.labels_from_ade_annotation(ann).tolist() == [[255, 0, 3, 23]]


def test_segmenter_with_a_stand_in_model(tmp_path):
    """Same input and output shape as SegFormer: (1,3,512,512) -> (1,150,128,128)."""
    pytest.importorskip("onnxruntime")
    onnx = pytest.importorskip("onnx")
    from onnx import TensorProto, helper, numpy_helper
    # 1x1 conv 3 -> 150 channels, then 4x average pooling: 512 -> 128
    w = np.zeros((150, 3, 1, 1), np.float32)
    w[3, 2, 0, 0] = 1.0                                    # "floor" follows the blue channel... of RGB
    w[0, 0, 0, 0] = 1.0                                    # "wall" follows the red channel
    graph = helper.make_graph(
        [helper.make_node("Conv", ["pixel_values", "w"], ["c"]),
         helper.make_node("AveragePool", ["c"], ["logits"], kernel_shape=[4, 4], strides=[4, 4])],
        "fake_segformer",
        [helper.make_tensor_value_info("pixel_values", TensorProto.FLOAT, [1, 3, 512, 512])],
        [helper.make_tensor_value_info("logits", TensorProto.FLOAT, [1, 150, 128, 128])],
        [numpy_helper.from_array(w, "w")])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    (tmp_path / "models").mkdir()
    onnx.save(model, str(tmp_path / "models" / roomseg.MODEL_NAME))
    seg = roomseg.segmenter(tmp_path)
    assert seg is not None
    img = np.zeros((300, 400, 3), np.uint8)
    img[:150] = (0, 0, 255)                                # BGR red on top  -> "wall"
    img[150:] = (255, 0, 0)                                # BGR blue below  -> "floor"
    lab = seg.labels(img)
    assert lab.shape == (300, 400)
    assert (lab[:120] == 0).mean() > 0.95 and (lab[180:] == 3).mean() > 0.95
