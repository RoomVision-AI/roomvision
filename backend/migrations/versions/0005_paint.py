"""paint layers: wall colours the user tapped on a room photo

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-19
"""
from pathlib import Path

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(filename: str) -> None:
    op.get_bind().exec_driver_sql((SQL_DIR / filename).read_text(encoding="utf-8"))


def upgrade() -> None:
    _run("0005_paint_up.sql")


def downgrade() -> None:
    _run("0005_paint_down.sql")
