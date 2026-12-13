from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Appointment, Department, Doctor, Notification, Patient, Slot
from app.services.notify_service import send_whatsapp_notification


async def run_due_t24_reminders(db: AsyncSession) -> list[Notification]:
    """
    Find confirmed/rescheduled appointments due within the next 24 hours that have not yet
    received a `t24_reminder` notification, and dispatch via WhatsApp (or simulated log).
    """
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(hours=24)

    stmt = (
        select(Appointment, Patient, Slot, Department, Doctor)
        .join(Patient, Patient.id == Appointment.patient_id)
        .join(Slot, Slot.id == Appointment.slot_id)
        .join(Department, Department.id == Appointment.department_id)
        .join(Doctor, Doctor.id == Appointment.doctor_id)
        .where(
            Appointment.status == "confirmed",
            Slot.start_time <= horizon,
            Slot.start_time >= now,
        )
    )
    rows = (await db.execute(stmt)).all()
    dispatched: list[Notification] = []

    for appt, patient, slot, dept, doc in rows:
        already = (
            await db.execute(
                select(Notification.id).where(
                    Notification.appointment_id == appt.id,
                    Notification.template_type == "t24_reminder",
                )
            )
        ).scalar_one_or_none()
        if already is not None:
            continue

        msg = (
            f"Reminder from Demo Multi-Specialty Hospital: {patient.full_name}, "
            f"your {dept.name} ({slot.modality}) appointment with {doc.name} is scheduled at "
            f"{slot.start_time.strftime('%Y-%m-%d %H:%M UTC')}. Directions: {dept.floor_directions}"
        )
        notif = await send_whatsapp_notification(
            db,
            patient_id=patient.id,
            appointment_id=appt.id,
            recipient_phone=patient.phone,
            template_type="t24_reminder",
            message_body=msg,
        )
        dispatched.append(notif)

    return dispatched
