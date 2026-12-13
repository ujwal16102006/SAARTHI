from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


def prepare_async_database_config(raw_url: str) -> tuple[str, dict[str, Any]]:
    """Normalize Postgres URLs for asyncpg and map sslmode query params cleanly."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://") :]
    elif url.startswith("postgresql+psycopg://"):
        url = "postgresql+asyncpg://" + url[len("postgresql+psycopg://") :]

    connect_args: dict[str, Any] = {}
    parsed = urlsplit(url)
    filtered_query: list[tuple[str, str]] = []
    for key, val in parse_qsl(parsed.query, keep_blank_values=True):
        lowered = key.lower()
        if lowered == "sslmode":
            mode = val.strip().lower()
            if mode in {"require", "verify-ca", "verify-full"}:
                connect_args["ssl"] = "require"
            elif mode == "prefer":
                connect_args["ssl"] = "prefer"
            continue
        if lowered == "channel_binding":
            continue
        filtered_query.append((key, val))

    normalized_url = urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, urlencode(filtered_query), parsed.fragment)
    )
    return normalized_url, connect_args


def _build_engine() -> AsyncEngine:
    settings = get_settings()
    db_url, connect_args = prepare_async_database_config(settings.DATABASE_URL)
    engine_kwargs: dict[str, Any] = {
        "echo": False,
        "pool_pre_ping": True,
    }
    if connect_args:
        engine_kwargs["connect_args"] = connect_args
    if settings.is_vercel or os.getenv("VERCEL", "").strip():
        engine_kwargs["poolclass"] = NullPool
    else:
        engine_kwargs["pool_size"] = 10
        engine_kwargs["max_overflow"] = 20
    return create_async_engine(db_url, **engine_kwargs)


engine: AsyncEngine = _build_engine()
AsyncSessionFactory = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionFactory() as session:
        yield session


def create_isolated_session() -> AsyncSession:
    """Create an independent session for out-of-band audit persistence after rollbacks."""
    return AsyncSessionFactory()
