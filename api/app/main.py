from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import AsyncSessionFactory, engine
from app.core.logging import configure_logging
from app.core.masking import sanitize_error_payload
from app.core.redis_client import EVENTS_CHANNEL, close_redis, get_redis
from app.routers import (
    admin_slots,
    agent_turn,
    auth,
    billing_reports,
    calls,
    departments,
    escalate,
    livekit_token,
    notify,
    patients,
    queue,
    rag,
    slots,
)

configure_logging()
settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    await close_redis()
    await engine.dispose()


app = FastAPI(
    title="Saarthi Hospital Operations API",
    description="Demo Multi-Specialty Hospital voice receptionist backend (7 hospital APIs + console telemetry).",
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def pii_safe_validation_handler(_request: Request, exc: RequestValidationError):
    safe_errors = sanitize_error_payload(exc.errors())
    return JSONResponse(status_code=422, content={"detail": safe_errors})


@app.exception_handler(HTTPException)
async def pii_safe_http_handler(_request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": sanitize_error_payload(exc.detail)},
        headers=exc.headers,
    )


@app.get("/health", tags=["health"])
async def health():
    pg_ok = False
    pgvector_ok = False
    redis_ok = False

    async with AsyncSessionFactory() as db:
        res = (await db.execute(text("SELECT 1"))).scalar_one()
        pg_ok = res == 1
        ext = (
            await db.execute(text("SELECT extname FROM pg_extension WHERE extname = 'vector'"))
        ).scalar_one_or_none()
        pgvector_ok = ext == "vector"

    redis_client = get_redis()
    redis_ok = bool(await redis_client.ping())

    healthy = pg_ok and pgvector_ok and redis_ok
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "ok" if healthy else "degraded",
            "postgres": "ok" if pg_ok else "error",
            "pgvector": "ok" if pgvector_ok else "error",
            "redis": "ok" if redis_ok else "error",
        },
    )


@app.websocket("/ws/console")
async def console_ws(websocket: WebSocket):
    await websocket.accept()
    redis_client = get_redis()
    pubsub = redis_client.pubsub()
    await pubsub.subscribe(EVENTS_CHANNEL)
    try:
        while True:
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if msg and msg.get("data"):
                await websocket.send_text(str(msg["data"]))
            await asyncio.sleep(0.05)
    except WebSocketDisconnect:
        pass
    finally:
        await pubsub.unsubscribe(EVENTS_CHANNEL)
        await pubsub.aclose()


app.include_router(auth.router)
app.include_router(patients.router)
app.include_router(departments.router)
app.include_router(slots.router)
app.include_router(queue.router)
app.include_router(billing_reports.router)
app.include_router(notify.router)
app.include_router(escalate.router)
app.include_router(calls.router)
app.include_router(agent_turn.router)
app.include_router(rag.router)
app.include_router(livekit_token.router)
app.include_router(admin_slots.router)
