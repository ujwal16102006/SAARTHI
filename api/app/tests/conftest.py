from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.database import AsyncSessionFactory, engine
from app.core.redis_client import close_redis, get_redis
from app.main import app
from app.seed import seed_database


async def _seed_once() -> None:
    async with AsyncSessionFactory() as db:
        await seed_database(db)
    await close_redis()
    await engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def prepare_database():
    asyncio.run(_seed_once())
    yield


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    async with LifespanManager(app) as manager:
        transport = ASGITransport(app=manager.app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
            yield ac


@pytest_asyncio.fixture
async def clean_calls():
    """Clean call-related transient rows after tests that create calls/turns."""
    yield
    async with AsyncSessionFactory() as db:
        async with db.begin():
            await db.execute(text("DELETE FROM escalations"))
            await db.execute(text("DELETE FROM tool_calls"))
            await db.execute(text("DELETE FROM transcript_turns"))
            await db.execute(text("DELETE FROM notifications"))
            await db.execute(text("DELETE FROM calls"))
    redis = get_redis()
    for pattern in ("saarthi:call:*", "saarthi:lookup:*", "saarthi:verify:*"):
        keys = [k async for k in redis.scan_iter(match=pattern)]
        if keys:
            await redis.delete(*keys)


@pytest.fixture
def isolated_offline_providers(monkeypatch):
    """Force deterministic local/simulated providers even when real .env credentials exist."""
    from app.core.config import get_settings

    for key in (
        "LIVEKIT_URL",
        "LIVEKIT_API_KEY",
        "LIVEKIT_API_SECRET",
        "TWILIO_ACCOUNT_SID",
        "TWILIO_AUTH_TOKEN",
        "TWILIO_WHATSAPP_FROM",
        "OPENAI_API_KEY",
        "LLM_API_KEY",
        "LLM_BASE_URL",
        "LLM_MODEL",
        "SMALLEST_API_KEY",
    ):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
