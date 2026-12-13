from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.masking import mask_pii_text, sanitize_tool_args
from app.core.redis_client import get_redis, publish_event, set_call_state
from app.core.security import require_nurse_or_supervisor, require_nurse_supervisor_or_service
from app.models import Call, Escalation, Staff, ToolCall
from app.routers.livekit_token import signal_livekit_room_ai_mute
from app.schemas.hospital import EscalateRequest, EscalationOut

router = APIRouter(prefix="/api/v1/escalate", tags=["escalate"])


def _to_out(esc: Escalation) -> EscalationOut:
    return EscalationOut(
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
        handoff_summary=esc.handoff_summary,
        summary_sent_at=esc.summary_sent_at,
        joined_at=esc.joined_at,
        status=esc.status,
    )


@router.post("", response_model=EscalationOut, status_code=status.HTTP_201_CREATED)
async def create_escalation(
    req: EscalateRequest,
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    async with db.begin():
        # Lock `calls` row FIRST to serialize strictly against concurrent book/reschedule calls
        call = (
            await db.execute(select(Call).where(Call.id == req.call_id).with_for_update())
        ).scalar_one_or_none()
        if call is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call session not found")

        nurse = (
            await db.execute(
                select(Staff)
                .where(Staff.role == "triage_nurse", Staff.is_available.is_(True))
                .order_by(Staff.extension.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        nurse_name = nurse.name if nurse else "Triage Nurse Priya"
        nurse_ext = nurse.extension if nurse else "204"

        call.is_escalated = True
        call.is_urgent = True
        call.escalated_at = call.escalated_at or now
        call.current_state = "ESCALATE"
        call.status = "escalating"
        call.state_path = [
            *(call.state_path or []),
            {"state": "ESCALATE", "ts": now.isoformat(), "reason": req.rule_id or req.trigger_type},
        ]

        safe_summary = mask_pii_text(req.handoff_summary)
        esc = Escalation(
            call_id=req.call_id,
            patient_id=req.patient_id or call.patient_id,
            rule_id=req.rule_id,
            matched_symptoms=mask_pii_text(req.matched_symptoms),
            trigger_type=req.trigger_type,
            llm_risk_label=req.llm_risk_label,
            llm_risk_score=req.llm_risk_score,
            action_taken=req.action_taken,
            assigned_nurse_name=nurse_name,
            assigned_nurse_ext=nurse_ext,
            handoff_summary=safe_summary,
            summary_sent_at=now,
            status="pending",
        )
        db.add(esc)

        db.add(
            ToolCall(
                call_id=req.call_id,
                tool_name=f"escalate(triage, {req.llm_risk_label})",
                args_summary=sanitize_tool_args({"rule_id": req.rule_id, "risk": req.llm_risk_label}),
                status_label="200 · escalated",
                http_status=200,
            )
        )
        await db.flush()
        await db.refresh(esc)

    await set_call_state(
        req.call_id,
        {
            "call_id": str(req.call_id),
            "patient_id": str(call.patient_id) if call.patient_id else None,
            "is_verified": call.is_verified,
            "current_state": call.current_state,
            "is_escalated": True,
            "is_urgent": True,
        },
    )
    await publish_event(
        {
            "type": "escalation",
            "call_id": str(req.call_id),
            "escalation_id": str(esc.id),
            "rule_id": esc.rule_id,
            "llm_risk_label": esc.llm_risk_label,
            "assigned_nurse_name": esc.assigned_nurse_name,
            "assigned_nurse_ext": esc.assigned_nurse_ext,
        }
    )
    return _to_out(esc)


@router.get("/active", response_model=list[EscalationOut])
async def list_active_escalations(
    _actor: dict = Depends(require_nurse_supervisor_or_service),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(Escalation)
            .where(Escalation.status.in_(("pending", "nurse_joined")))
            .order_by(Escalation.summary_sent_at.desc())
        )
    ).scalars().all()
    return [_to_out(e) for e in rows]


@router.post("/{escalation_id}/takeover", response_model=EscalationOut)
async def takeover_escalation(
    escalation_id: UUID,
    _actor: dict = Depends(require_nurse_supervisor_or_service),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    async with db.begin():
        target_call_id = (
            await db.execute(select(Escalation.call_id).where(Escalation.id == escalation_id))
        ).scalar_one_or_none()
        if target_call_id is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Escalation not found")

        # Preserve strict lock order: calls -> escalations
        call = (
            await db.execute(select(Call).where(Call.id == target_call_id).with_for_update())
        ).scalar_one_or_none()
        esc = (
            await db.execute(select(Escalation).where(Escalation.id == escalation_id).with_for_update())
        ).scalar_one_or_none()
        if esc is None or call is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Escalation not found")

        esc.status = "nurse_joined"
        esc.joined_at = now
        call.is_escalated = True
        call.current_state = "HUMAN_TAKEOVER"
        call.status = "human_takeover"
        call.state_path = [*(call.state_path or []), {"state": "HUMAN_TAKEOVER", "ts": now.isoformat()}]
        await db.flush()
        await db.refresh(esc)

    room_name = call.livekit_room or f"saarthi-call-{call.id}"
    await signal_livekit_room_ai_mute(room_name=room_name, call_id=call.id, actor="triage_nurse")
    return _to_out(esc)


@router.post("/{escalation_id}/resolve", response_model=EscalationOut)
async def resolve_escalation(
    escalation_id: UUID,
    user: dict = Depends(require_nurse_or_supervisor),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    actor = str(user.get("sub", "nurse"))
    async with db.begin():
        target_call_id = (
            await db.execute(select(Escalation.call_id).where(Escalation.id == escalation_id))
        ).scalar_one_or_none()
        if target_call_id is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Escalation not found")

        call = (
            await db.execute(select(Call).where(Call.id == target_call_id).with_for_update())
        ).scalar_one_or_none()
        esc = (
            await db.execute(select(Escalation).where(Escalation.id == escalation_id).with_for_update())
        ).scalar_one_or_none()
        if esc is None or call is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Escalation not found")

        esc.status = "resolved"
        call.status = "ended"
        call.ended_at = call.ended_at or now
        db.add(
            ToolCall(
                call_id=call.id,
                tool_name="resolve_escalation()",
                args_summary=f"actor={actor}",
                status_label="200 · resolved",
                http_status=200,
            )
        )
        await db.flush()
        await db.refresh(esc)

    try:
        await get_redis().delete(f"saarthi:call:{call.id}:mute")
    except Exception:
        pass

    await publish_event(
        {"type": "escalation_resolved", "call_id": str(call.id), "escalation_id": str(esc.id)}
    )
    return _to_out(esc)
