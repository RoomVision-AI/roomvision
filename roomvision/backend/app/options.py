"""The choices a user makes when setting up a room, and which furniture suits which room.
These are rules (knowledge), so they live in code, not in the database: the ontology (F-27)
will take them over."""
from __future__ import annotations

ROOM_TYPES = [
    {"code": "living_room", "label": "Living room"},
    {"code": "bedroom", "label": "Bedroom"},
    {"code": "dining_room", "label": "Dining room"},
    {"code": "kitchen", "label": "Kitchen"},
    {"code": "kids_room", "label": "Kids' room"},
    {"code": "office", "label": "Home office"},
    {"code": "hallway", "label": "Hallway"},
    {"code": "other", "label": "Something else"},
]

# The style codes the ontology and CLIP will use. Default set until the team decides (F-26, F-27).
STYLES = [
    {"code": "modern", "label": "Modern", "description": "Clean lines, solid colours, low and wide shapes"},
    {"code": "minimalist", "label": "Minimalist", "description": "Very few pieces, calm neutral tones, nothing extra"},
    {"code": "scandinavian", "label": "Scandinavian", "description": "Light wood, soft textiles, bright and cosy"},
    {"code": "classic", "label": "Classic", "description": "Curved details, rich fabrics, carved wood"},
]

# Which categories (by words in their slug) belong in which room, most important first.
ROOM_FURNITURE = {
    "living_room": ["sofa", "armchair", "coffee", "tv", "shelf", "pouf", "console", "table"],
    "bedroom": ["bed", "wardrobe", "nightstand", "bedside", "dresser", "chest", "mattress", "mirror"],
    "dining_room": ["dining", "chair", "table", "sideboard", "buffet", "showcase"],
    "kitchen": ["kitchen", "stool", "chair", "table"],
    "kids_room": ["kid", "child", "bunk", "bed", "desk", "wardrobe"],
    "office": ["desk", "office", "computer", "chair", "shelf", "bookcase"],
    "hallway": ["hall", "shoe", "wardrobe", "mirror", "console", "hanger"],
    "other": [],
}

ROOM_CODES = {r["code"] for r in ROOM_TYPES}
STYLE_CODES = {s["code"] for s in STYLES}


def room_relevance(room_type: str | None, category_slug: str) -> int:
    """Lower = more relevant to this room. Unrelated categories come last."""
    words = ROOM_FURNITURE.get(room_type or "other", [])
    for i, w in enumerate(words):
        if w in category_slug:
            return i
    return 100
