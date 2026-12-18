from PIL import Image, ImageDraw

from scraper.image_check import inspect_image


def test_studio_shot_on_white(tmp_path):
    im = Image.new("RGB", (800, 600), (250, 250, 250))
    ImageDraw.Draw(im).rectangle([150, 200, 650, 500], fill=(120, 110, 100))   # the sofa
    im.save(tmp_path / "white.jpg")
    info = inspect_image(tmp_path / "white.jpg")
    assert info.white_background and (info.width, info.height) == (800, 600)


def test_room_scene_is_not_white(tmp_path):
    im = Image.new("RGB", (800, 600), (200, 185, 160))                        # beige wall
    ImageDraw.Draw(im).rectangle([0, 420, 800, 600], fill=(140, 100, 70))     # wooden floor
    im.save(tmp_path / "room.jpg")
    assert not inspect_image(tmp_path / "room.jpg").white_background


def test_not_an_image(tmp_path):
    (tmp_path / "x.jpg").write_text("<html>Error 404</html>")
    assert inspect_image(tmp_path / "x.jpg") is None
