from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.redis_client import get_redis, publish_event, set_call_state
from app.core.security import (
    SESSION_COOKIE_NAME,
    decode_session_token,
    require_nurse_or_supervisor,
)
from app.models import Call, Escalation, ToolCall

logger = logging.getLogger("saarthi.livekit")

router = APIRouter(prefix="/api/v1/livekit", tags=["livekit"])


class LiveKitTokenRequest(BaseModel):
    role: str = "patient"  # patient | supervisor | nurse
    call_id: UUID | None = None
    room_name: str | None = None
    identity: str | None = None


class LiveKitTokenResponse(BaseModel):
    mode: str  # livekit | simulated
    livekit_url: str | None
    room_name: str
    token: str
    identity: str
    call_id: UUID | None = None


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _sign_livekit_jwt(
    api_key: str,
    api_secret: str,
    *,
    identity: str,
    name: str,
    room_name: str,
    metadata: dict | None = None,
) -> str:
    now = int(time.time())
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    claims: dict = {
        "exp": now + 3600,
        "iss": api_key,
        "nbf": now - 5,
        "sub": identity,
        "name": name,
        "video": {
            "room": room_name,
            "roomJoin": True,
            "canPublish": True,
            "canSubscribe": True,
            "canPublishData": True,
        },
    }
    if metadata is not None:
        claims["metadata"] = json.dumps(metadata, separators=(",", ":"))
    payload = _b64url(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = hmac.new(api_secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url(sig)}"


async def signal_livekit_room_ai_mute(
    *,
    room_name: str,
    call_id: UUID,
    actor: str,
) -> dict[str, object]:
    """
    Propagates human takeover AI audio mute to Redis (for local worker & WS console)
    and, when LiveKit server credentials are configured, directly to the active
    LiveKit room via RoomService (data packet + SFU agent track mute).
    """
    redis = get_redis()
    await redis.set(f"saarthi:call:{call_id}:mute", "1", ex=3600)
    await set_call_state(
        call_id,
        {
            "call_id": str(call_id),
            "current_state": "HUMAN_TAKEOVER",
            "is_escalated": True,
            "agent_muted": True,
        },
    )
    event_payload = {
        "type": "human_takeover",
        "call_id": str(call_id),
        "room_name": room_name,
        "agent_muted": True,
        "actor": actor,
    }
    await publish_event(event_payload)

    settings = get_settings()
    livekit_signaled = False
    muted_tracks = 0
    if settings.LIVEKIT_URL and settings.LIVEKIT_API_KEY and settings.LIVEKIT_API_SECRET and room_name:
        try:
            from livekit import api as lk_api  # type: ignore[import-untyped]

            async with lk_api.LiveKitAPI(
                settings.LIVEKIT_URL,
                settings.LIVEKIT_API_KEY,
                settings.LIVEKIT_API_SECRET,
            ) as client:
                await client.room.send_data(
                    lk_api.SendDataRequest(
                        room=room_name,
                        data=json.dumps(event_payload).encode("utf-8"),
                        kind=lk_api.DataPacket.Kind.RELIABLE,
                        topic="saarthi.events",
                    )
                )
                livekit_signaled = True

                parts_resp = await client.room.list_participants(
                    lk_api.ListParticipantsRequest(room=room_name)
                )
                for participant in getattr(parts_resp, "participants", []):
                    identity = getattr(participant, "identity", "") or ""
                    kind = getattr(participant, "kind", None)
                    is_agent = identity.startswith("agent-") or "saarthi-agent" in identity or str(kind) == "AGENT" or kind == 4
                    if not is_agent:
                        continue
                    for track in getattr(participant, "tracks", []):
                        track_sid = getattr(track, "sid", "")
                        if track_sid:
                            await client.room.mute_published_track(
                                lk_api.MuteRoomTrackRequest(
                                    room=room_name,
                                    identity=identity,
                                    track_sid=track_sid,
                                    muted=True,
                                )
                            )
                            muted_tracks += 1
        except Exception as exc:
            logger.debug("LiveKit room mute dispatch skipped/unavailable for %s: %s", room_name, exc)

    return {
        "livekit_signaled": livekit_signaled,
        "sfu_muted_tracks": muted_tracks,
    }


@router.post("/token", response_model=LiveKitTokenResponse)
async def issue_livekit_token(
    req: LiveKitTokenRequest,
    saarthi_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
):
    role = req.role.lower()
    if role not in ("patient", "supervisor", "nurse"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported role")

    if role in ("supervisor", "nurse"):
        if not saarthi_session:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
        user_claims = decode_session_token(saarthi_session)
        user_role = str(user_claims.get("role", ""))
        if user_role not in ("supervisor", "nurse", "triage_nurse"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions for audio handoff")

    room_name = req.room_name or (f"saarthi-call-{req.call_id}" if req.call_id else f"saarthi-room-{int(time.time())}")
    identity = req.identity or f"{role}-{req.call_id.hex[:8] if req.call_id else int(time.time())}-{int(time.time()) % 10000}"

    if req.call_id is not None:
        call = (await db.execute(select(Call).where(Call.id == req.call_id))).scalar_one_or_none()
        if call is not None and not call.livekit_room:
            call.livekit_room = room_name
            await db.commit()
        try:
            redis = get_redis()
            await redis.set(f"saarthi:room:{room_name}", str(req.call_id), ex=86400)
        except Exception:
            pass

    settings = get_settings()
    if settings.LIVEKIT_URL and settings.LIVEKIT_API_KEY and settings.LIVEKIT_API_SECRET:
        jwt_token = _sign_livekit_jwt(
            settings.LIVEKIT_API_KEY,
            settings.LIVEKIT_API_SECRET,
            identity=identity,
            name={"patient": "Patient Caller", "nurse": "Triage Nurse", "supervisor": "Supervisor"}[role],
            room_name=room_name,
            metadata={"role": role, "call_id": str(req.call_id) if req.call_id else None},
        )
        return LiveKitTokenResponse(
            mode="livekit",
            livekit_url=settings.LIVEKIT_URL,
            room_name=room_name,
            token=jwt_token,
            identity=identity,
            call_id=req.call_id,
        )

    return LiveKitTokenResponse(
        mode="simulated",
        livekit_url=None,
        room_name=room_name,
        token=f"simulated-token-{role}-{room_name}",
        identity=identity,
        call_id=req.call_id,
    )


@router.get("/agent-status")
async def get_agent_status(room_name: str | None = Query(default=None)):
    """Report real-time LiveKit configuration, AI worker Redis heartbeat, and room agent presence."""
    settings = get_settings()
    livekit_configured = bool(settings.LIVEKIT_URL and settings.LIVEKIT_API_KEY and settings.LIVEKIT_API_SECRET)
    worker_online = False
    try:
        worker_online = bool(await get_redis().get("saarthi:worker:heartbeat"))
    except Exception:
        worker_online = False

    agent_in_room = False
    participant_identities: list[str] = []
    if livekit_configured and room_name:
        try:
            from livekit import api as lk_api  # type: ignore[import-untyped]

            async with lk_api.LiveKitAPI(
                settings.LIVEKIT_URL,
                settings.LIVEKIT_API_KEY,
                settings.LIVEKIT_API_SECRET,
            ) as client:
                resp = await client.room.list_participants(
                    lk_api.ListParticipantsRequest(room=room_name)
                )
                for p in getattr(resp, "participants", []):
                    ident = str(getattr(p, "identity", "") or "")
                    kind = getattr(p, "kind", None)
                    participant_identities.append(ident)
                    if ident.startswith("agent-") or "saarthi-agent" in ident or str(kind) == "AGENT" or kind == 4:
                        agent_in_room = True
        except Exception:
            agent_in_room = False

    return {
        "mode": "livekit" if livekit_configured else "simulated",
        "livekit_configured": livekit_configured,
        "worker_online": worker_online,
        "agent_in_room": agent_in_room,
        "participants": participant_identities,
    }


@router.post("/calls/{call_id}/takeover")
async def supervisor_takeover_call(
    call_id: UUID,
    user: dict = Depends(require_nurse_or_supervisor),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    actor = str(user.get("sub", "supervisor"))
    async with db.begin():
        call = (
            await db.execute(select(Call).where(Call.id == call_id).with_for_update())
        ).scalar_one_or_none()
        if call is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call not found")

        call.current_state = "HUMAN_TAKEOVER"
        call.status = "human_takeover"
        call.state_path = [
            *(call.state_path or []),
            {"state": "HUMAN_TAKEOVER", "ts": now.isoformat(), "actor": actor},
        ]
        room_name = call.livekit_room or f"saarthi-call-{call_id}"

        escs = (
            await db.execute(
                select(Escalation)
                .where(Escalation.call_id == call_id, Escalation.status == "pending")
                .with_for_update()
            )
        ).scalars().all()
        for esc in escs:
            esc.status = "nurse_joined"
            esc.joined_at = now

        db.add(
            ToolCall(
                call_id=call_id,
                tool_name="takeover_call()",
                args_summary=f"actor={actor}",
                status_label="200 · human_active",
                http_status=200,
            )
        )

    mute_info = await signal_livekit_room_ai_mute(room_name=room_name, call_id=call_id, actor=actor)
    return {
        "ok": True,
        "call_id": str(call_id),
        "room_name": room_name,
        "current_state": "HUMAN_TAKEOVER",
        "agent_muted": True,
        **mute_info,
    }
