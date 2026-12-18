"""Where local data lives (same layout as the scraper): C:\\roomvision\\data\\..."""
import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_DIR / ".env")
DATA_DIR = Path(os.environ.get("RV_DATA_DIR", BACKEND_DIR.parent / "data"))
CUTOUT_DIR = DATA_DIR / "cutouts"
OUTPUT_DIR = DATA_DIR / "renders"
