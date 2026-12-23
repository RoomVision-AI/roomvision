"""Read one saved Vega product page and return the facts we store.

Where each fact comes from (checked on real pages, 12 Dec 2026):
  * name, brand, photos, stock status, current price -> the page's schema.org "Product" block
  * store product number                             -> <input name="product_id">
  * regular price, sale price                        -> <div class="price" data-price-unit=...
                                                         data-special-unit=... data-has-special=...>
  * promotion end date                               -> "Ակցիան գործում է՝ 10/12/26 - 31/12/26"
  * dimensions, style, everything else               -> the ".short-attribute" rows
Note: the attribute "Ապրանքանիշ" (brand) says "Գերմանիա" on every page we saw, so the
brand is taken from the Product block instead.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import unquote, urlsplit

from bs4 import BeautifulSoup


class ParseError(Exception):
    """The page does not look like a Vega product page any more (layout changed?)."""


# Vega's style names -> our style codes. Unknown names are kept in specs and reported,
# so the team can add them here (the codes must match the ontology).
STYLE_MAP = {
    "Մոդեռն": "modern",
}

# The folder a product sits in tells us its category. Our slugs for the ones we know;
# any other folder name is used as the slug as it is (e.g. "armchairs").
CATEGORY_BY_SEGMENT = {
    "sofas": "sofa",
}


def category_from_url(url: str) -> str | None:
    folders = urlsplit(url).path.strip("/").split("/")[:-1]
    if not folders:
        return None
    return CATEGORY_BY_SEGMENT.get(folders[-1], folders[-1])

# Armenian letters used in Vega's dimension labels. Sofas and poufs: "ԼxԽxԲ (սմ)" = length,
# depth, height. Tables: "(ԵxԼxԲ)սմ" = length (Ե), width (Լ, here the depth), height.
DIM_LETTERS = {"Լ": "width_cm", "Խ": "depth_cm", "Բ": "height_cm"}
DIM_LETTERS_WITH_E = {"Ե": "width_cm", "Լ": "depth_cm", "Բ": "height_cm"}
STYLE_LABEL = "Ոճը"


@dataclass
class ParsedImage:
    url: str
    position: int
    view_type: str      # room_scene / detail / unknown (white-background check comes later)


@dataclass
class ParsedProduct:
    external_id: str
    url: str
    name: str
    model: str | None
    brand: str | None
    category_slug: str | None
    price_amd: int
    regular_price_amd: int | None
    promo_until: date | None
    availability: str                       # in_stock / out_of_stock / unknown
    width_cm: float | None
    depth_cm: float | None
    height_cm: float | None
    store_style_raw: str | None
    style_code: str | None
    specs: dict = field(default_factory=dict)
    images: list[ParsedImage] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _product_block(soup: BeautifulSoup) -> dict:
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("@type") == "Product":
            return data
    raise ParseError("no schema.org Product block")


def _attributes(soup: BeautifulSoup) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for row in soup.select(".short-attributes-groups .short-attribute"):
        name, text = row.select_one(".attr-name"), row.select_one(".attr-text")
        if name and text:
            attrs[name.get_text(" ", strip=True)] = text.get_text(" ", strip=True)
    return attrs



# Plausible outer sizes, in cm. A reading outside these is treated as ambiguous.
# Sofas and armchairs keep the strict check (it catches '320×247×87/160', a 160 cm high sofa);
# other furniture (poufs, tables, TV units, wardrobes) can be small or tall.
SANE_CM = {"width_cm": (50, 500), "depth_cm": (40, 400), "height_cm": (40, 130)}
SANE_CM_BY_CATEGORY = {"sofa": SANE_CM, "armchairs": SANE_CM}
SANE_CM_OTHER = {"width_cm": (15, 600), "depth_cm": (15, 400), "height_cm": (10, 260)}


def parse_dimensions(attrs: dict[str, str], category: str | None = "sofa") -> tuple[dict, str | None]:
    """Find the row whose label has three dimension letters, e.g. 'Բազմոցի չափսերը ԼxԽxԲ (սմ)' or a
    table's 'Չափսերը փակ վիճ. (ԵxԼxԲ)սմ', and read the outer size. Two-letter rows such as the
    sleeping area 'Քնատեղի չափսեր ԽxԼ (սմ)' are ignored. Tables also have an 'open position' row
    (բաց վիճ.); the closed one is used, and a row without numbers ('Չբացվող', not extendable) is skipped.

    Corner sofas give two values for one side, e.g. '282×210/105×84': we keep the larger one,
    because the renderer needs the outer box. If a reading is implausible (e.g. '320×247×87/160'
    would make the sofa 160 cm high), nothing is stored and the product is listed for a manual
    check: a wrong size is worse than no size. Furniture sold as several modules
    ('40x31x90/60x31x34') has no single box and is also left for a manual check."""
    sane = SANE_CM_BY_CATEGORY.get(category or "", SANE_CM if category is None else SANE_CM_OTHER)
    rows = []
    for label, value in attrs.items():
        m = re.search(r"([ԵԼԽԲ])\s*[xх×]\s*([ԵԼԽԲ])\s*[xх×]\s*([ԵԼԽԲ])", label)
        if m and "սմ" in label and re.search(r"\d", value):
            rows.append((0 if "փակ" in label else 1, label, value, m.groups()))
    for _, label, value, letters in sorted(rows, key=lambda r: r[0]):
        names = DIM_LETTERS_WITH_E if "Ե" in letters else DIM_LETTERS
        if len(set(letters)) != 3 or not all(l in names for l in letters):
            continue
        groups = [g for g in re.split(r"\s*[xXхХ×*]\s*", value.strip()) if g]
        if len(groups) != 3:
            return {}, f"dimension row '{value}' does not have 3 parts: check by hand"
        dims, corner = {}, False
        for letter, group in zip(letters, groups):
            numbers = [float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", group)]
            if not numbers:
                return {}, f"dimension row '{value}' has an empty part: check by hand"
            corner = corner or len(numbers) > 1
            dims[names[letter]] = max(numbers)
        for key, (low, high) in sane.items():
            if not low <= dims.get(key, low) <= high:
                return {}, f"dimension row '{value}' is ambiguous ({key} would be {dims[key]:g}): check by hand"
        note = f"corner sofa: outer box taken from '{value}'" if corner else None
        return dims, note
    return {}, "no dimension row found"


def classify_image(url: str) -> str | None:
    """Guess the photo type from Vega's file names. None = skip (video thumbnails)."""
    name = unquote(urlsplit(url).path).lower()
    if "/video/" in name:
        return None
    file = name.rsplit("/", 1)[-1]
    if re.search(r"\bint(?:er)?-\d+x\d+\.\w+$", file):     # "...(2)int-1500x1500.jpg", "... inter-1500x1500.jpg"
        return "room_scene"
    if "info" in file:
        return "detail"
    return "unknown"


def _promo_until(soup: BeautifulSoup, price_div) -> date | None:
    text = price_div.get_text(" ", strip=True) if price_div else ""
    m = re.search(r"(\d{2})/(\d{2})/(\d{2})\s*-\s*(\d{2})/(\d{2})/(\d{2})", text)
    if not m:
        return None
    d, mo, y = int(m.group(4)), int(m.group(5)), int(m.group(6))
    return date(2000 + y, mo, d)


def parse_product_page(html: str, url: str) -> ParsedProduct:
    soup = BeautifulSoup(html, "lxml")
    block = _product_block(soup)
    warnings: list[str] = []

    pid = soup.find("input", attrs={"name": "product_id"})
    if not pid or not pid.get("value"):
        raise ParseError("no product_id field")

    price_div = soup.select_one("div.price[data-price-unit]")
    offers = block.get("offers") or {}
    if price_div is not None:
        regular = int(price_div["data-price-unit"])
        special = int(price_div.get("data-special-unit") or 0)
        has_special = price_div.get("data-has-special") == "1" and 0 < special < regular
        price = special if has_special else regular
        regular_price = regular if has_special else None
    elif offers.get("price"):
        price, regular_price = int(float(offers["price"])), None
        warnings.append("price block missing, used the Product block price")
    else:
        raise ParseError("no price")
    if offers.get("price") and int(float(offers["price"])) != price:
        warnings.append(f"price mismatch: block {offers['price']} vs page {price}")

    availability = {"https://schema.org/InStock": "in_stock",
                    "https://schema.org/OutOfStock": "out_of_stock"}.get(offers.get("availability"), "unknown")

    page_url = block.get("url") or url
    category = category_from_url(page_url)
    attrs = _attributes(soup)
    dims, dim_note = parse_dimensions(attrs, category)
    if dim_note:
        warnings.append(dim_note)
        if dims:                                   # corner sofa: keep the explanation with the data
            attrs = {**attrs, "_dimensions_note": dim_note}
    style_raw = attrs.get(STYLE_LABEL)
    style_code = STYLE_MAP.get(style_raw) if style_raw else None
    if style_raw and not style_code:
        warnings.append(f"unknown Vega style '{style_raw}' (add it to STYLE_MAP)")

    images, position = [], 0
    for img_url in block.get("image") or []:
        view = classify_image(img_url)
        if view is None:
            continue
        images.append(ParsedImage(img_url, position, view))
        position += 1

    brand = (block.get("brand") or {}).get("name") if isinstance(block.get("brand"), dict) else block.get("brand")
    return ParsedProduct(
        external_id=pid["value"], url=page_url, name=block.get("name", "").strip(),
        model=block.get("model"), brand=brand, category_slug=category,
        price_amd=price, regular_price_amd=regular_price,
        promo_until=_promo_until(soup, price_div) if regular_price else None,
        availability=availability,
        width_cm=dims.get("width_cm"), depth_cm=dims.get("depth_cm"), height_cm=dims.get("height_cm"),
        store_style_raw=style_raw, style_code=style_code,
        specs=attrs, images=images, warnings=warnings,
    )
