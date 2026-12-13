from __future__ import annotations

import json
import secrets
from typing import Any
from uuid import UUID

import redis.asyncio as aioredis

from app.core.config import get_settings

EVENTS_CHANNEL = "saarthi:events"

_redis_client: aioredis.Redis | None = None


def get_redis() -> aioredis.Redis:
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        _redis_client = aioredis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
        )
    return _redis_client


async def close_redis() -> None:
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None


async def set_call_state(call_id: UUID, state_payload: dict[str, Any]) -> None:
    client = get_redis()
    await client.set(f"saarthi:call:{call_id}:state", json.dumps(state_payload), ex=86400)


async def get_call_state(call_id: UUID) -> dict[str, Any] | None:
    client = get_redis()
    raw = await client.get(f"saarthi:call:{call_id}:state")
    return json.loads(raw) if raw else None


async def create_lookup_token(patient_id: UUID) -> str:
    client = get_redis()
    token = secrets.token_urlsafe(24)
    await client.set(f"saarthi:lookup:{token}", str(patient_id), ex=600)
    return token


async def resolve_lookup_token(token: str) -> UUID | None:
    client = get_redis()
    raw = await client.get(f"saarthi:lookup:{token}")
    return UUID(raw) if raw else None


async def create_verify_token(patient_id: UUID) -> str:
    client = get_redis()
    token = secrets.token_urlsafe(32)
    await client.set(f"saarthi:verify:token:{token}", str(patient_id), ex=1800)
    await client.set(f"saarthi:verify:patient:{patient_id}", token, ex=1800)
    return token


async def verify_patient_token(token: str, patient_id: UUID) -> bool:
    client = get_redis()
    stored = await client.get(f"saarthi:verify:token:{token}")
    return stored == str(patient_id)


async def publish_event(event: dict[str, Any]) -> None:
    client = get_redis()
    await client.publish(EVENTS_CHANNEL, json.dumps(event, default=str))
