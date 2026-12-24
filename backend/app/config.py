"""Settings, all from environment variables (backend/.env locally, the host's settings when deployed)."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_DIR / ".env")

DATABASE_URL = os.environ.get("DATABASE_URL", "")
DATA_DIR = Path(os.environ.get("RV_DATA_DIR", BACKEND_DIR.parent / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
RENDER_DIR = DATA_DIR / "renders" / "app"
MAX_PHOTO_SIDE = int(os.environ.get("MAX_PHOTO_SIDE", "1600"))   # uploads are resized to this
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "15"))
# The built web app (npm run build). When it exists, the API serves it too, so one address
# runs everything (no CORS, HTTPS from the host, installable on iPhone).
WEB_DIST = Path(os.environ.get("RV_WEB_DIST", BACKEND_DIR.parent / "web" / "dist"))
CORS_ORIGINS = [o.strip() for o in os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]

# Invite-only access: ACCESS_CODES="lilit=code1,mariam=code2,selina=code3,jury=code4"
# Each name gets a stable user id, so projects are kept per person. This stands in for
# Supabase Auth until we add real accounts (the scraped photos must not be public anyway).
_NS = uuid.UUID("6f0e4a52-6c1e-4d0c-9a39-6e0d2a5f7b11")


def access_codes() -> dict[str, tuple[str, uuid.UUID]]:
    codes = {}
    for pair in os.environ.get("ACCESS_CODES", "").split(","):
        if "=" in pair:
            name, code = (s.strip() for s in pair.split("=", 1))
            if name and len(code) >= 6:
                codes[code] = (name, uuid.uuid5(_NS, name))
    return codes
