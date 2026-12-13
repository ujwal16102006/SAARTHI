from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import create_isolated_session
from app.core.masking import sanitize_tool_args
from app.core.redis_client import publish_event
from app.models import Appointment, Call, Escalation, Slot, ToolCall

logger = logging.getLogger("saarthi.booking")


async def _safe_publish_booking_event(appt: Appointment, action: str) -> None:
    try:
        await publish_event(
            {
                "type": "appointment_updated",
                "action": action,
                "appointment_id": str(appt.id),
                "status": appt.status,
            }
        )
    except Exception:
        pass


class SlotGuardRejection(Exception):
    """Raised inside transaction before rollback when call/safety/identity checks fail."""

    def __init__(
        self,
        *,
        status_code: int,
        detail: str,
        call_id: UUID,
        tool_name: str,
        args_summary: str,
        skipped_reason: str,
    ) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.call_id = call_id
        self.tool_name = tool_name
        self.args_summary = args_summary
        self.skipped_reason = skipped_reason


async def _record_skipped_tool_call(rej: SlotGuardRejection) -> None:
    """Persist skipped audit trail out-of-band after main transaction rolls back."""
    async with create_isolated_session() as audit_db:
        async with audit_db.begin():
            audit_db.add(
                ToolCall(
                    call_id=rej.call_id,
                    tool_name=rej.tool_name,
                    args_summary=rej.args_summary,
                    status_label=f"SKIPPED · {rej.skipped_reason}",
                    http_status=rej.status_code,
                    skipped_reason=rej.skipped_reason,
                )
            )


async def _assert_call_ready_for_slot_mutation(
    db: AsyncSession,
    *,
    call_id: UUID,
    patient_id: UUID,
    target_slot_id: UUID,
    tool_name: str,
    args_summary: str,
) -> Call:
    """
    Lock the `calls` row FOR UPDATE and verify all mandatory safety, identity,
    ownership, and confirmation invariants before any slot/appointment mutation.
    """
    call = (
        await db.execute(select(Call).where(Call.id == call_id).with_for_update())
    ).scalar_one_or_none()
    if call is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Call session not found",
        )

    active_escalation = (
        await db.execute(
            select(Escalation.id)
            .where(
                Escalation.call_id == call_id,
                Escalation.status.in_(("pending", "nurse_joined")),
            )
            .limit(1)
        )
    ).scalar_one_or_none()

    if (
        call.is_escalated
        or call.current_state in ("ESCALATE", "HUMAN_TAKEOVER")
        or active_escalation is not None
    ):
        raise SlotGuardRejection(
            status_code=status.HTTP_409_CONFLICT,
            detail="Action blocked: active safety escalation",
            call_id=call_id,
            tool_name=tool_name,
            args_summary=args_summary,
            skipped_reason="safety",
        )

    if not call.is_verified:
        raise SlotGuardRejection(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Caller identity is not verified",
            call_id=call_id,
            tool_name=tool_name,
            args_summary=args_summary,
            skipped_reason="unverified",
        )

    if call.patient_id is None or call.patient_id != patient_id:
        raise SlotGuardRejection(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Call patient mismatch",
            call_id=call_id,
            tool_name=tool_name,
            args_summary=args_summary,
            skipped_reason="patient_mismatch",
        )

    payload: dict[str, Any] = call.booking_confirmation_payload or {}
    confirmed_slot = payload.get("slot_id")
    if (
        not call.booking_confirmed
        or call.booking_confirmed_at is None
        or (confirmed_slot is not None and str(confirmed_slot) != str(target_slot_id))
    ):
        raise SlotGuardRejection(
            status_code=status.HTTP_409_CONFLICT,
            detail="Caller confirmation must be recorded for this slot before persisting appointment",
            call_id=call_id,
            tool_name=tool_name,
            args_summary=args_summary,
            skipped_reason="unconfirmed",
        )

    return call


async def book_slot_for_call(
    db: AsyncSession,
    *,
    call_id: UUID,
    patient_id: UUID,
    slot_id: UUID,
    reason: str,
) -> Appointment:
    args_summary = sanitize_tool_args({"call_id": call_id, "patient_id": patient_id, "slot_id": slot_id})
    try:
        async with db.begin():
            call = await _assert_call_ready_for_slot_mutation(
                db,
                call_id=call_id,
                patient_id=patient_id,
                target_slot_id=slot_id,
                tool_name="book_appointment()",
                args_summary=args_summary,
            )

            slot = (
                await db.execute(select(Slot).where(Slot.id == slot_id).with_for_update())
            ).scalar_one_or_none()
            if slot is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Slot not found")
            if slot.status != "available":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Slot already booked or unavailable",
                )

            slot.status = "booked"
            slot.version += 1

            appointment = Appointment(
                patient_id=patient_id,
                slot_id=slot.id,
                department_id=slot.department_id,
                doctor_id=slot.doctor_id,
                reason=reason,
                status="confirmed",
                reminder_scheduled_at=slot.start_time - timedelta(hours=24),
            )
            db.add(appointment)

            # Consume confirmation so subsequent bookings require a fresh explicit readback
            call.booking_confirmed = False
            call.booking_confirmed_at = None
            call.booking_confirmation_payload = None

            db.add(
                ToolCall(
                    call_id=call_id,
                    tool_name="book_appointment()",
                    args_summary=args_summary,
                    status_label="200 · booked",
                    http_status=200,
                )
            )
            await db.flush()
            await db.refresh(appointment)
        await _safe_publish_booking_event(appointment, "booked")
        return appointment
    except SlotGuardRejection as rej:
        await _record_skipped_tool_call(rej)
        raise HTTPException(status_code=rej.status_code, detail=rej.detail) from rej
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Slot already booked (conflict)",
        ) from exc


async def reschedule_slot_for_call(
    db: AsyncSession,
    *,
    call_id: UUID,
    patient_id: UUID,
    appointment_id: UUID,
    new_slot_id: UUID,
    reason: str,
    prep_sent: bool,
) -> Appointment:
    args_summary = sanitize_tool_args(
        {
            "call_id": call_id,
            "patient_id": patient_id,
            "appointment_id": appointment_id,
            "new_slot_id": new_slot_id,
        }
    )
    try:
        async with db.begin():
            call = await _assert_call_ready_for_slot_mutation(
                db,
                call_id=call_id,
                patient_id=patient_id,
                target_slot_id=new_slot_id,
                tool_name="reschedule_appointment()",
                args_summary=args_summary,
            )

            old_appt = (
                await db.execute(
                    select(Appointment).where(Appointment.id == appointment_id).with_for_update()
                )
            ).scalar_one_or_none()
            if old_appt is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found")
            if old_appt.patient_id != patient_id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Appointment patient mismatch")
            if old_appt.status != "confirmed":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Only confirmed appointments can be rescheduled",
                )
            if old_appt.slot_id == new_slot_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="New slot must differ from current slot",
                )

            # Deterministic ascending UUID order eliminates AB/BA deadlocks across concurrent reschedules
            slot_ids = sorted([old_appt.slot_id, new_slot_id])
            locked_slots = (
                await db.execute(
                    select(Slot).where(Slot.id.in_(slot_ids)).order_by(Slot.id.asc()).with_for_update()
                )
            ).scalars().all()
            slot_map = {s.id: s for s in locked_slots}
            old_slot = slot_map.get(old_appt.slot_id)
            new_slot = slot_map.get(new_slot_id)
            if old_slot is None or new_slot is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Slot not found")
            if old_slot.status != "booked":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Current slot is not in booked state",
                )
            if new_slot.status != "available":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Target slot already booked or unavailable",
                )

            old_slot.status = "available"
            old_slot.version += 1

            new_slot.status = "booked"
            new_slot.version += 1

            old_appt.status = "rescheduled"
            old_appt.updated_at = datetime.now(timezone.utc)

            new_appt = Appointment(
                patient_id=patient_id,
                slot_id=new_slot.id,
                department_id=new_slot.department_id,
                doctor_id=new_slot.doctor_id,
                rescheduled_from_id=old_appt.id,
                reason=reason or old_appt.reason,
                status="confirmed",
                prep_sent=prep_sent,
                reminder_scheduled_at=new_slot.start_time - timedelta(hours=24),
            )
            db.add(new_appt)

            call.booking_confirmed = False
            call.booking_confirmed_at = None
            call.booking_confirmation_payload = None

            db.add(
                ToolCall(
                    call_id=call_id,
                    tool_name="reschedule_appointment()",
                    args_summary=args_summary,
                    status_label="200 · rescheduled",
                    http_status=200,
                )
            )
            await db.flush()
            await db.refresh(new_appt)
        await _safe_publish_booking_event(new_appt, "rescheduled")
        return new_appt
    except SlotGuardRejection as rej:
        await _record_skipped_tool_call(rej)
        raise HTTPException(status_code=rej.status_code, detail=rej.detail) from rej
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Target slot already booked (conflict)",
        ) from exc


async def admin_book_slot(
    db: AsyncSession,
    *,
    patient_id: UUID,
    slot_id: UUID,
    reason: str,
    actor: str,
) -> Appointment:
    try:
        async with db.begin():
            slot = (
                await db.execute(select(Slot).where(Slot.id == slot_id).with_for_update())
            ).scalar_one_or_none()
            if slot is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Slot not found")
            if slot.status != "available":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Slot already booked or unavailable",
                )

            slot.status = "booked"
            slot.version += 1

            appointment = Appointment(
                patient_id=patient_id,
                slot_id=slot.id,
                department_id=slot.department_id,
                doctor_id=slot.doctor_id,
                reason=reason,
                status="confirmed",
                reminder_scheduled_at=slot.start_time - timedelta(hours=24),
            )
            db.add(appointment)
            await db.flush()
            await db.refresh(appointment)
            logger.info("actor_type=admin actor=%s booked slot_id=%s", actor, slot_id)
        await _safe_publish_booking_event(appointment, "admin_booked")
        return appointment
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Slot already booked (conflict)",
        ) from exc


async def admin_reschedule_slot(
    db: AsyncSession,
    *,
    patient_id: UUID,
    appointment_id: UUID,
    new_slot_id: UUID,
    reason: str,
    prep_sent: bool,
    actor: str,
) -> Appointment:
    try:
        async with db.begin():
            old_appt = (
                await db.execute(
                    select(Appointment).where(Appointment.id == appointment_id).with_for_update()
                )
            ).scalar_one_or_none()
            if old_appt is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found")
            if old_appt.patient_id != patient_id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Appointment patient mismatch")
            if old_appt.status != "confirmed":
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Appointment is not confirmed")
            if old_appt.slot_id == new_slot_id:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="New slot must differ")

            slot_ids = sorted([old_appt.slot_id, new_slot_id])
            locked_slots = (
                await db.execute(
                    select(Slot).where(Slot.id.in_(slot_ids)).order_by(Slot.id.asc()).with_for_update()
                )
            ).scalars().all()
            slot_map = {s.id: s for s in locked_slots}
            old_slot = slot_map.get(old_appt.slot_id)
            new_slot = slot_map.get(new_slot_id)
            if old_slot is None or new_slot is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Slot not found")
            if new_slot.status != "available":
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Target slot unavailable")

            old_slot.status = "available"
            old_slot.version += 1
            new_slot.status = "booked"
            new_slot.version += 1
            old_appt.status = "rescheduled"
            old_appt.updated_at = datetime.now(timezone.utc)

            new_appt = Appointment(
                patient_id=patient_id,
                slot_id=new_slot.id,
                department_id=new_slot.department_id,
                doctor_id=new_slot.doctor_id,
                rescheduled_from_id=old_appt.id,
                reason=reason or old_appt.reason,
                status="confirmed",
                prep_sent=prep_sent,
                reminder_scheduled_at=new_slot.start_time - timedelta(hours=24),
            )
            db.add(new_appt)
            await db.flush()
            await db.refresh(new_appt)
            logger.info("actor_type=admin actor=%s rescheduled appointment_id=%s", actor, appointment_id)
        await _safe_publish_booking_event(new_appt, "admin_rescheduled")
        return new_appt
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Target slot already booked (conflict)",
        ) from exc


async def admin_cancel_slot(
    db: AsyncSession,
    *,
    appointment_id: UUID,
    reason: str,
    actor: str,
) -> Appointment:
    async with db.begin():
        appt = (
            await db.execute(select(Appointment).where(Appointment.id == appointment_id).with_for_update())
        ).scalar_one_or_none()
        if appt is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found")
        if appt.status != "confirmed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only confirmed appointments can be cancelled",
            )

        slot = (
            await db.execute(select(Slot).where(Slot.id == appt.slot_id).with_for_update())
        ).scalar_one_or_none()
        if slot is not None:
            slot.status = "available"
            slot.version += 1

        appt.status = "cancelled"
        appt.reason = reason or appt.reason
        appt.updated_at = datetime.now(timezone.utc)
        await db.flush()
        await db.refresh(appt)
        logger.info("actor_type=admin actor=%s cancelled appointment_id=%s", actor, appointment_id)
    await _safe_publish_booking_event(appt, "admin_cancelled")
    return appt
