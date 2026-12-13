from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.masking import mask_phone, mask_pii_text
from app.core.redis_client import get_redis, publish_event, set_call_state
from app.core.security import require_any_staff_or_service
from app.models import Call, Escalation, ToolCall, TranscriptTurn
from app.schemas.hospital import (
    CallConfirmBookingRequest,
    CallCreateRequest,
    CallDetailOut,
    CallSummaryOut,
    DashboardMetricsOut,
    EscalationOut,
    ToolCallOut,
    TranscriptTurnCreateRequest,
    TranscriptTurnOut,
)
from app.services.latency_service import compute_dashboard_metrics, recompute_call_latency

router = APIRouter(prefix="/api/v1/calls", tags=["calls"])


def _summary_out(c: Call) -> CallSummaryOut:
    return CallSummaryOut(
        id=c.id,
        livekit_room=c.livekit_room,
        patient_id=c.patient_id,
        caller_phone_masked=c.caller_phone_masked,
        current_state=c.current_state,
        state_path=c.state_path or [],
        language=c.language,
        intent=c.intent,
        status=c.status,
        is_urgent=c.is_urgent,
        is_escalated=c.is_escalated,
        is_verified=c.is_verified,
        booking_confirmed=c.booking_confirmed,
        extracted_data=c.extracted_data or {},
        p50_latency_ms=c.p50_latency_ms,
        p95_latency_ms=c.p95_latency_ms,
        started_at=c.started_at,
        ended_at=c.ended_at,
    )


@router.post("", response_model=CallSummaryOut, status_code=status.HTTP_201_CREATED)
async def create_call(req: CallCreateRequest, db: AsyncSession = Depends(get_db)):
    now = datetime.now(timezone.utc)
    masked = mask_phone(req.caller_phone) if req.caller_phone != "Unknown" else "Unknown"
    call = Call(
        livekit_room=req.livekit_room,
        caller_phone_masked=masked or "Unknown",
        current_state="GREETING",
        state_path=[{"state": "GREETING", "ts": now.isoformat()}],
        language=req.language,
        status="active",
    )
    db.add(call)
    await db.commit()
    await db.refresh(call)
    await set_call_state(
        call.id,
        {
            "call_id": str(call.id),
            "current_state": call.current_state,
            "is_verified": False,
            "is_escalated": False,
            "patient_id": None,
        },
    )
    await publish_event({"type": "call_started", "call_id": str(call.id), "language": call.language})
    return _summary_out(call)


@router.get("/metrics", response_model=DashboardMetricsOut)
async def get_metrics(
    _actor: dict = Depends(require_any_staff_or_service),
    db: AsyncSession = Depends(get_db),
):
    return await compute_dashboard_metrics(db)


@router.get("", response_model=list[CallSummaryOut])
async def list_calls(
    _actor: dict = Depends(require_any_staff_or_service),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(Call).order_by(Call.is_urgent.desc(), Call.started_at.desc()).limit(100)
        )
    ).scalars().all()
    return [_summary_out(c) for c in rows]


@router.get("/{call_id}", response_model=CallDetailOut)
async def get_call_detail(
    call_id: UUID,
    _actor: dict = Depends(require_any_staff_or_service),
    db: AsyncSession = Depends(get_db),
):
    call = (await db.execute(select(Call).where(Call.id == call_id))).scalar_one_or_none()
    if call is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call not found")

    turns = (
        await db.execute(
            select(TranscriptTurn)
            .where(TranscriptTurn.call_id == call_id)
            .order_by(TranscriptTurn.created_at.asc())
        )
    ).scalars().all()
    tools = (
        await db.execute(
            select(ToolCall).where(ToolCall.call_id == call_id).order_by(ToolCall.created_at.asc())
        )
    ).scalars().all()
    esc = (
        await db.execute(
            select(Escalation)
            .where(Escalation.call_id == call_id)
            .order_by(Escalation.summary_sent_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    summary = _summary_out(call)
    return CallDetailOut(
        **summary.model_dump(),
        transcripts=[
            TranscriptTurnOut(
                id=t.id,
                speaker=t.speaker,
                text=mask_pii_text(t.text),
                language=t.language,
                offset_sec=t.offset_sec,
                latency_ms=t.latency_ms,
                latency_mode=t.latency_mode,
                created_at=t.created_at,
            )
            for t in turns
        ],
        tool_calls=[
            ToolCallOut(
                id=tc.id,
                tool_name=tc.tool_name,
                args_summary=mask_pii_text(tc.args_summary),
                status_label=tc.status_label,
                http_status=tc.http_status,
                duration_ms=tc.duration_ms,
                skipped_reason=tc.skipped_reason,
                created_at=tc.created_at,
            )
            for tc in tools
        ],
        escalation=(
            EscalationOut(
                id=esc.id,
                call_id=esc.call_id,
                patient_id=esc.patient_id,
                rule_id=esc.rule_id,
                matched_symptoms=esc.matched_symptoms,
                trigger_type=esc.trigger_type,
                llm_risk_label=esc.llm_risk_label,
                llm_risk_score=esc.llm_risk_score,
                action_taken=esc.action_taken,
                assigned_nurse_name=esc.assigned_nurse_name,
                assigned_nurse_ext=esc.assigned_nurse_ext,
                handoff_summary=mask_pii_text(esc.handoff_summary),
                summary_sent_at=esc.summary_sent_at,
                joined_at=esc.joined_at,
                status=esc.status,
            )
            if esc
            else None
        ),
    )


@router.post("/{call_id}/confirm", response_model=CallSummaryOut)
async def confirm_call_booking(
    call_id: UUID,
    req: CallConfirmBookingRequest,
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    async with db.begin():
        call = (
            await db.execute(select(Call).where(Call.id == call_id).with_for_update())
        ).scalar_one_or_none()
        if call is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call not found")

        call.booking_confirmed = bool(req.caller_confirmed)
        call.booking_confirmed_at = now if req.caller_confirmed else None
        call.booking_confirmation_payload = (
            {
                "patient_name": req.patient_name,
                "department": req.department,
                "doctor": req.doctor,
                "slot_id": str(req.slot_id),
                "slot_time_display": req.slot_time_display,
            }
            if req.caller_confirmed
            else None
        )
        await db.flush()
        await db.refresh(call)
    return _summary_out(call)


@router.post("/{call_id}/turns", response_model=TranscriptTurnOut, status_code=status.HTTP_201_CREATED)
async def append_transcript_turn(
    call_id: UUID,
    req: TranscriptTurnCreateRequest,
    db: AsyncSession = Depends(get_db),
):
    async with db.begin():
        call = (await db.execute(select(Call).where(Call.id == call_id))).scalar_one_or_none()
        if call is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call not found")
        turn = TranscriptTurn(
            call_id=call_id,
            speaker=req.speaker,
            text=mask_pii_text(req.text),
            language=req.language,
            offset_sec=req.offset_sec,
            latency_ms=req.latency_ms,
            latency_mode=req.latency_mode,
        )
        db.add(turn)
        await db.flush()
        if req.speaker == "saarthi" and req.latency_ms is not None:
            await recompute_call_latency(db, call_id)
        await db.refresh(turn)
    return TranscriptTurnOut(
        id=turn.id,
        speaker=turn.speaker,
        text=turn.text,
        language=turn.language,
        offset_sec=turn.offset_sec,
        latency_ms=turn.latency_ms,
        latency_mode=turn.latency_mode,
        created_at=turn.created_at,
    )


@router.post("/{call_id}/end", response_model=CallSummaryOut)
async def end_call(
    call_id: UUID,
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    async with db.begin():
        call = (
            await db.execute(select(Call).where(Call.id == call_id).with_for_update())
        ).scalar_one_or_none()
        if call is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call not found")

        if call.current_state not in ("ESCALATE", "HUMAN_TAKEOVER"):
            call.current_state = "ENDED"
            call.state_path = [*(call.state_path or []), {"state": "ENDED", "ts": now.isoformat()}]
        call.status = "ended"
        call.ended_at = call.ended_at or now
        await db.flush()
        await db.refresh(call)

    try:
        redis = get_redis()
        await redis.delete(f"saarthi:call:{call_id}:mute")
    except Exception:
        pass

    await set_call_state(
        call_id,
        {
            "call_id": str(call_id),
            "current_state": call.current_state,
            "is_verified": call.is_verified,
            "is_escalated": call.is_escalated,
            "status": "ended",
        },
    )
    await publish_event({"type": "call_ended", "call_id": str(call_id), "current_state": call.current_state})
    return _summary_out(call)
