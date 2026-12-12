"""RoomVision AI Alembic environment for the catalog and later migrations.

Reads DATABASE_URL from backend/.env. No secrets should be committed.
"""
import os
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import create_engine, pool

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)

backend_dir = Path(__file__).resolve().parents[1]
load_dotenv(backend_dir / '.env')
url = os.getenv('DATABASE_URL', '').strip()
if not url:
    raise RuntimeError(
        'DATABASE_URL not configured. Copy backend/.env.example to backend/.env '
        'and paste your Supabase Session pooler URL (with postgresql+psycopg://).'
    )
if not url.startswith('postgresql+psycopg://'):
    raise RuntimeError('DATABASE_URL must start with postgresql+psycopg://')

target_metadata = None  # SQL migrations are authored explicitly, not autogen.


def run_migrations_offline() -> None:
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={'paramstyle': 'named'},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
