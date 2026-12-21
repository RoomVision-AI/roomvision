from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from uuid import UUID

from fastapi import Header, HTTPException
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from app import config


@lru_cache
def engine() -> Engine:
    if not config.DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not set")
    return create_engine(config.DATABASE_URL, pool_pre_ping=True, pool_size=5, max_overflow=5)


@dataclass
class User:
    name: str
    id: UUID


def current_user(x_access_code: str = Header(default="")) -> User:
    hit = config.access_codes().get(x_access_code)
    if hit is None:
        raise HTTPException(401, "missing or wrong access code")
    return User(*hit)
