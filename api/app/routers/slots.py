from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models import Department, Doctor, Slot
from app.schemas.hospital import (
    AppointmentOut,
    SlotBookRequest,
    SlotOut,
    SlotRescheduleRequest,
)
from app.services.booking_service import book_slot_for_call, reschedule_slot_for_call

router = APIRouter(prefix="/api/v1/slots", tags=["slots"])


@router.get("", response_model=list[SlotOut])
async def list_slots(
    department: str | None = Query(default=None),
    modality: str | None = Query(default=None),
    slot_date: date | None = Query(default=None, alias="date"),
    doctor_id: UUID | None = Query(default=None),
    only_available: bool = Query(default=True),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Slot, Department.code, Doctor.name)
        .join(Department, Department.id == Slot.department_id)
        .join(Doctor, Doctor.id == Slot.doctor_id)
        .order_by(Slot.start_time.asc())
    )
    if only_available:
        stmt = stmt.where(Slot.status == "available")
    if department:
        stmt = stmt.where(Department.code == department.strip().upper())
    if modality:
        stmt = stmt.where(Slot.modality == modality.strip().upper())
    if doctor_id:
        stmt = stmt.where(Slot.doctor_id == doctor_id)
    if slot_date:
        start_dt = datetime.combine(slot_date, time.min, tzinfo=timezone.utc)
        end_dt = start_dt + timedelta(days=1)
        stmt = stmt.where(Slot.start_time >= start_dt, Slot.start_time < end_dt)

    rows = (await db.execute(stmt)).all()
    return [
        SlotOut(
            id=slot.id,
            department_id=slot.department_id,
            department_code=dept_code,
            doctor_id=slot.doctor_id,
            doctor_name=doc_name,
            modality=slot.modality,
            start_time=slot.start_time,
            end_time=slot.end_time,
            status=slot.status,
        )
        for slot, dept_code, doc_name in rows
    ]


@router.post("/book", response_model=AppointmentOut, status_code=201)
async def book_slot(
    req: SlotBookRequest,
    db: AsyncSession = Depends(get_db),
):
    appt = await book_slot_for_call(
        db,
        call_id=req.call_id,
        patient_id=req.patient_id,
        slot_id=req.slot_id,
        reason=req.reason,
    )
    return AppointmentOut(
        id=appt.id,
        patient_id=appt.patient_id,
        slot_id=appt.slot_id,
        department_id=appt.department_id,
        doctor_id=appt.doctor_id,
        rescheduled_from_id=appt.rescheduled_from_id,
        reason=appt.reason,
        status=appt.status,
        prep_sent=appt.prep_sent,
        reminder_scheduled_at=appt.reminder_scheduled_at,
        created_at=appt.created_at,
        updated_at=appt.updated_at,
    )


@router.post("/reschedule", response_model=AppointmentOut)
async def reschedule_slot(
    req: SlotRescheduleRequest,
    db: AsyncSession = Depends(get_db),
):
    appt = await reschedule_slot_for_call(
        db,
        call_id=req.call_id,
        patient_id=req.patient_id,
        appointment_id=req.appointment_id,
        new_slot_id=req.new_slot_id,
        reason=req.reason,
        prep_sent=req.prep_sent,
    )
    return AppointmentOut(
        id=appt.id,
        patient_id=appt.patient_id,
        slot_id=appt.slot_id,
        department_id=appt.department_id,
        doctor_id=appt.doctor_id,
        rescheduled_from_id=appt.rescheduled_from_id,
        reason=appt.reason,
        status=appt.status,
        prep_sent=appt.prep_sent,
        reminder_scheduled_at=appt.reminder_scheduled_at,
        created_at=appt.created_at,
        updated_at=appt.updated_at,
    )
