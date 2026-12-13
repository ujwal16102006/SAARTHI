from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import AsyncSessionFactory
from app.models import (
    Appointment,
    BillingReport,
    Department,
    Doctor,
    Patient,
    QueueEntry,
    Slot,
    Staff,
)


async def seed_database(db: AsyncSession) -> None:
    """Idempotently populate Demo Multi-Specialty Hospital reference data."""
    settings = get_settings()
    tz = ZoneInfo(settings.HOSPITAL_TIMEZONE)

    # 1. Departments
    dept_specs = [
        {
            "code": "CARDIO",
            "name": "Cardiology",
            "floor_directions": "Ground Floor, Wing A (follow red cardiology floor markers past main reception).",
        },
        {
            "code": "ORTHO",
            "name": "Orthopedics",
            "floor_directions": "1st Floor, Wing B (take Lift Bank 2 to Level 1, turn right).",
        },
        {
            "code": "RAD",
            "name": "Radiology",
            "floor_directions": "Basement Diagnostics Block B-1 (take Diagnostic Lift near Pharmacy).",
        },
        {
            "code": "GEN_MED",
            "name": "General Medicine",
            "floor_directions": "Ground Floor, Wing C (left corridor after registration desk).",
        },
    ]
    depts: dict[str, Department] = {}
    for spec in dept_specs:
        dept = (await db.execute(select(Department).where(Department.code == spec["code"]))).scalar_one_or_none()
        if dept is None:
            dept = Department(**spec, is_active=True)
            db.add(dept)
            await db.flush()
        depts[spec["code"]] = dept

    # 2. Doctors
    doc_specs = [
        ("CARDIO", "Dr. S. Rao", "Interventional Cardiology", "210"),
        ("ORTHO", "Dr. K. Verma", "Orthopedic & Joint Replacement", "215"),
        ("RAD", "Dr. A. Menon", "Diagnostic Radiology & MRI", "220"),
        ("GEN_MED", "Dr. M. Iyer", "Internal Medicine", "225"),
    ]
    doctors: dict[str, Doctor] = {}
    for code, name, spec, ext in doc_specs:
        doc = (await db.execute(select(Doctor).where(Doctor.name == name))).scalar_one_or_none()
        if doc is None:
            doc = Doctor(
                department_id=depts[code].id,
                name=name,
                specialization=spec,
                is_on_duty=True,
                extension=ext,
            )
            db.add(doc)
            await db.flush()
        doctors[code] = doc

    # 3. Staff (Triage nurse & supervisor)
    staff_specs = [
        ("Triage Nurse Priya", "triage_nurse", "204", "+919800000204"),
        ("Duty Supervisor", "supervisor", "201", "+919800000201"),
    ]
    for name, role, ext, phone in staff_specs:
        member = (await db.execute(select(Staff).where(Staff.name == name))).scalar_one_or_none()
        if member is None:
            db.add(Staff(name=name, role=role, extension=ext, phone=phone, is_available=True))
    await db.flush()

    # 4. Returning Patients
    patient_specs = [
        {
            "mrn": "MRN-3108",
            "full_name": "Lakshmi R.",
            "phone": "+919849000619",
            "dob": date(1978, 6, 14),
            "preferred_language": "te",
        },
        {
            "mrn": "MRN-2205",
            "full_name": "Arif K.",
            "phone": "+919811000884",
            "dob": date(1985, 11, 3),
            "preferred_language": "en",
        },
        {
            "mrn": "MRN-4471",
            "full_name": "Rohan S.",
            "phone": "+919800000412",
            "dob": date(1981, 2, 19),
            "preferred_language": "hinglish",
        },
    ]
    patients: dict[str, Patient] = {}
    for pspec in patient_specs:
        pat = (await db.execute(select(Patient).where(Patient.mrn == pspec["mrn"]))).scalar_one_or_none()
        if pat is None:
            pat = Patient(**pspec)
            db.add(pat)
            await db.flush()
        patients[pspec["mrn"]] = pat

    # 5. Slots (3 days forward, 4 slots/day per dept)
    existing_slots = (await db.execute(select(Slot.id).limit(1))).scalar_one_or_none()
    if existing_slots is None:
        base_day = datetime.now(tz).replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=1)
        slot_hours = [9, 10, 14, 16]
        rad_slots: list[Slot] = []
        for day_offset in range(3):
            day_dt = base_day + timedelta(days=day_offset)
            for code in ("CARDIO", "ORTHO", "RAD", "GEN_MED"):
                modality = "MRI" if code == "RAD" else "OPD"
                for hr in slot_hours:
                    start_dt = day_dt.replace(hour=hr).astimezone(timezone.utc)
                    end_dt = start_dt + timedelta(minutes=30)
                    slot = Slot(
                        department_id=depts[code].id,
                        doctor_id=doctors[code].id,
                        modality=modality,
                        start_time=start_dt,
                        end_time=end_dt,
                        status="available",
                        version=1,
                    )
                    db.add(slot)
                    if code == "RAD":
                        rad_slots.append(slot)
        await db.flush()

        # Book Lakshmi R.'s initial MRI slot so Journey B reschedule works out of the box
        if rad_slots:
            lakshmi_slot = rad_slots[0]
            lakshmi_slot.status = "booked"
            db.add(
                Appointment(
                    patient_id=patients["MRN-3108"].id,
                    slot_id=lakshmi_slot.id,
                    department_id=depts["RAD"].id,
                    doctor_id=doctors["RAD"].id,
                    reason="MRI Scan (Lumbar Spine)",
                    status="confirmed",
                    prep_sent=False,
                    reminder_scheduled_at=lakshmi_slot.start_time - timedelta(hours=24),
                )
            )
            await db.flush()

    # 6. Cardiology Queue (14 waiting patients, 22 min avg wait, Dr. S. Rao)
    existing_queue = (
        await db.execute(
            select(QueueEntry.id)
            .where(QueueEntry.department_id == depts["CARDIO"].id, QueueEntry.status == "waiting")
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing_queue is None:
        for idx in range(14):
            db.add(
                QueueEntry(
                    department_id=depts["CARDIO"].id,
                    doctor_id=doctors["CARDIO"].id,
                    patient_id=None,
                    status="waiting",
                    estimated_wait_min=22,
                )
            )
        await db.flush()

    # 7. Billing & Reports
    existing_reports = (await db.execute(select(BillingReport.id).limit(1))).scalar_one_or_none()
    if existing_reports is None:
        db.add_all(
            [
                BillingReport(
                    patient_id=patients["MRN-2205"].id,
                    record_type="lab_report",
                    title="Complete Lipid Profile",
                    status="ready",
                    amount_inr=Decimal("950.00"),
                    summary="Report ready for collection or doctor review at Cardiology OPD.",
                ),
                BillingReport(
                    patient_id=patients["MRN-2205"].id,
                    record_type="invoice",
                    title="OPD Consultation & Diagnostics",
                    status="paid",
                    amount_inr=Decimal("1450.00"),
                    summary="Settled via UPI.",
                ),
                BillingReport(
                    patient_id=patients["MRN-3108"].id,
                    record_type="imaging_report",
                    title="MRI Scan Booking Deposit",
                    status="paid",
                    amount_inr=Decimal("3500.00"),
                    summary="Pre-authorized for Radiology MRI slot.",
                ),
            ]
        )

    await db.commit()


async def _run() -> None:
    async with AsyncSessionFactory() as db:
        await seed_database(db)


if __name__ == "__main__":
    asyncio.run(_run())
