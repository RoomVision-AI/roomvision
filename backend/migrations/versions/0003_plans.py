"""plans: plans, plan items (shopping checklist), planner steps, renders

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-12

The SQL lives in migrations/sql/ so it can be read and reviewed as plain SQL.
"""
from pathlib import Path

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def _run(filename: str) -> None:
    sql = (SQL_DIR / filename).read_text(encoding="utf-8")
    op.get_bind().exec_driver_sql(sql)


def upgrade() -> None:
    _run("0003_plans_up.sql")


def downgrade() -> None:
    _run("0003_plans_down.sql")
