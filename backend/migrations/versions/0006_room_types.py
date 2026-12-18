"""more room types (dining room, kitchen, kids room, office, hallway)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-19
"""
from pathlib import Path

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(filename: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / filename).read_text(encoding="utf-8"))


def upgrade() -> None:
    _run("0006_room_types_up.sql")


def downgrade() -> None:
    _run("0006_room_types_down.sql")
