"""Parser tests on real Vega pages saved on 12 Dec 2026 (tests/fixtures/vega/).
If Vega changes its website, these tell us exactly what broke."""
from datetime import date
from pathlib import Path

import pytest

from scraper.vega_parser import ParseError, classify_image, parse_dimensions, parse_product_page

FIX = Path(__file__).parent / "fixtures" / "vega"


def page(name):
    return parse_product_page((FIX / f"{name}.html").read_text(encoding="utf-8"), "unused")


@pytest.mark.parametrize("name, pid, price, regular, dims", [
    ("alyaska", "302901", 299_500, 679_900, (210, 100, 80)),
    ("angel1",  "304386", 149_900, 199_900, (100, 95, 70)),
    ("angel2",  "344275", 275_900, 319_900, (170, 95, 70)),
])
def test_real_pages(name, pid, price, regular, dims):
    p = page(name)
    assert p.external_id == pid
    assert (p.price_amd, p.regular_price_amd) == (price, regular)
    assert p.promo_until == date(2026, 12, 31)
    assert (p.width_cm, p.depth_cm, p.height_cm) == dims
    assert p.brand == "HOBEL"                       # not the attribute that says "Germany"
    assert p.category_slug == "sofa"
    assert p.style_code == "modern" and p.store_style_raw == "Մոդեռն"
    assert p.availability == "in_stock"
    assert p.name.startswith("Բազմոց HOBEL")
    assert p.url.startswith("https://vega.am/") and p.url.endswith(".html")
    assert p.warnings == []


def test_images_ordered_and_classified():
    p = page("alyaska")
    assert [i.position for i in p.images] == list(range(len(p.images)))
    assert p.images[0].view_type == "room_scene"
    assert not any("/video/" in i.url for i in p.images)      # video thumbnails skipped
    assert {i.view_type for i in p.images} <= {"room_scene", "detail", "unknown"}


def test_sleeping_area_is_not_taken_as_sofa_size():
    dims, problem = parse_dimensions({"Քնատեղի չափսեր ԽxԼ (սմ)": "90x142",
                                      "Բազմոցի չափսերը ԼxԽxԲ (սմ)": "210x100x80"})
    assert dims == {"width_cm": 210, "depth_cm": 100, "height_cm": 80} and problem is None


def test_missing_dimensions_is_a_warning_not_a_crash():
    dims, problem = parse_dimensions({"Ոճը": "Մոդեռն"})
    assert dims == {} and "no dimension row" in problem


def test_classify_image_names():
    base = "https://vega.am/image/cache/catalog/Angel/sofa/"
    assert classify_image(base + "X%20(2)int-1500x1500.jpg") == "room_scene"
    assert classify_image(base + "X%20(1)%20inter-1500x1500.jpg") == "room_scene"
    assert classify_image(base + "X%20info%20(3)-1500x1500.jpg") == "detail"
    assert classify_image(base + "X%20(5)-1500x1500.jpg") == "unknown"
    assert classify_image("https://vega.am/image/cache/catalog/video/abc-1500x1500.jpg") is None


def test_not_a_product_page():
    with pytest.raises(ParseError):
        parse_product_page("<html><body>Maintenance</body></html>", "x")


LABEL = "Բազմոցի չափսերը ԼxԽxԲ (սմ)"


@pytest.mark.parametrize("value, expected", [
    ("210x100x80", (210, 100, 80)),
    ("282×210/105×84", (282, 210, 84)),     # corner sofa, real Vega value (307800)
    ("210 × 100 × 80", (210, 100, 80)),
])
def test_dimension_values(value, expected):
    dims, _ = parse_dimensions({LABEL: value})
    assert (dims["width_cm"], dims["depth_cm"], dims["height_cm"]) == expected


def test_corner_sofa_is_noted():
    _, note = parse_dimensions({LABEL: "282×210/105×84"})
    assert note.startswith("corner sofa")


@pytest.mark.parametrize("value", [
    "320×247×87/160",        # real Vega value (318364): 160 cm high is impossible
    "320×247×87×160",        # four parts
    "Ոչ",
])
def test_ambiguous_dimensions_are_not_guessed(value):
    dims, note = parse_dimensions({LABEL: value})
    assert dims == {} and "check by hand" in note
