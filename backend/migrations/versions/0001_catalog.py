"""catalog: stores, import logbook, categories, products, styles, prices, images

Revision ID: 0001
Revises:
Create Date: 2026-12-01

The SQL lives in migrations/sql/ so it can be read and reviewed as plain SQL.
"""
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(filename: str) -> None:
    sql = (SQL_DIR / filename).read_text(encoding="utf-8")
    # exec_driver_sql sends the file as it is (several statements, no parameters)
    op.get_bind().exec_driver_sql(sql)


def upgrade() -> None:
    _run("0001_catalog_up.sql")


def downgrade() -> None:
    _run("0001_catalog_down.sql")
