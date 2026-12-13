from __future__ import annotations

import json
import re
import secrets
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.masking import mask_mrn, mask_phone
from app.core.redis_client import get_redis
from app.core.security import require_reception_or_supervisor, require_supervisor
from app.models import Appointment, Department, Doctor, Patient, Slot
from app.schemas.hospital import (
    AdminAppointmentDetailOut,
    AdminPatientRegisterRequest,
    AdminPatientSummaryOut,
    AdminSlotBookRequest,
    AdminSlotCancelRequest,
    AdminSlotRescheduleRequest,
    AppointmentOut,
    OperationalSettingsOut,
    OperationalSettingsUpdate,
    PatientRegisterResponse,
)
from app.services.booking_service import admin_book_slot, admin_cancel_slot, admin_reschedule_slot

router = APIRouter(prefix="/api/v1/admin", tags=["admin-desk"])

_SETTINGS_REDIS_KEY = "saarthi:ops:settings"


def _normalize_phone_strict(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    if raw.strip().startswith("+") and 10 <= len(digits) <= 15:
        return f"+{digits}"
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return f"+{digits}"
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail="Enter a valid 10-digit Indian mobile number or +E.164 phone number",
    )


@router.post("/slots/book", response_model=AppointmentOut, status_code=201)
async def admin_book(
    req: AdminSlotBookRequest,
    user: dict = Depends(require_reception_or_supervisor),
    db: AsyncSession = Depends(get_db),
):
    appt = await admin_book_slot(
        db,
        patient_id=req.patient_id,
        slot_id=req.slot_id,
        reason=req.reason,
        actor=str(user.get("sub", "supervisor")),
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


@router.post("/slots/reschedule", response_model=AppointmentOut)
async def admin_reschedule(
    req: AdminSlotRescheduleRequest,
    user: dict = Depends(require_reception_or_supervisor),
    db: AsyncSession = Depends(get_db),
):
    appt = await admin_reschedule_slot(
        db,
        patient_id=req.patient_id,
        appointment_id=req.appointment_id,
        new_slot_id=req.new_slot_id,
        reason=req.reason,
        prep_sent=req.prep_sent,
        actor=str(user.get("sub", "supervisor")),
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


@router.post("/slots/cancel", response_model=AppointmentOut)
async def admin_cancel(
    req: AdminSlotCancelRequest,
    user: dict = Depends(require_reception_or_supervisor),
    db: AsyncSession = Depends(get_db),
):
    appt = await admin_cancel_slot(
        db,
        appointment_id=req.appointment_id,
        reason=req.reason,
        actor=str(user.get("sub", "receptionist")),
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


@router.get("/appointments", response_model=list[AdminAppointmentDetailOut])
async def list_admin_appointments(
    status_filter: str | None = Query(default=None),
    q: str | None = Query(default=None),
    user: dict = Depends(require_reception_or_supervisor),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(Appointment, Patient, Department, Doctor, Slot)
        .join(Patient, Patient.id == Appointment.patient_id)
        .join(Department, Department.id == Appointment.department_id)
        .join(Doctor, Doctor.id == Appointment.doctor_id)
        .join(Slot, Slot.id == Appointment.slot_id)
        .order_by(Appointment.created_at.desc())
        .limit(100)
    )
    if status_filter and status_filter != "all":
        stmt = stmt.where(Appointment.status == status_filter.strip().lower())
    rows = (await db.execute(stmt)).all()
    q_low = q.strip().lower() if q else ""
    out: list[AdminAppointmentDetailOut] = []
    for appt, pat, dept, doc, slot in rows:
        if q_low and not (
            q_low in pat.full_name.lower()
            or q_low in pat.mrn.lower()
            or q_low in dept.name.lower()
            or q_low in doc.name.lower()
        ):
            continue
        out.append(
            AdminAppointmentDetailOut(
                id=appt.id,
                patient_id=pat.id,
                patient_name=pat.full_name,
                masked_mrn=mask_mrn(pat.mrn),
                masked_phone=mask_phone(pat.phone),
                department_code=dept.code,
                department_name=dept.name,
                doctor_name=doc.name,
                modality=slot.modality,
                slot_id=slot.id,
                start_time=slot.start_time,
                end_time=slot.end_time,
                status=appt.status,
                reason=appt.reason,
                prep_sent=appt.prep_sent,
                rescheduled_from_id=appt.rescheduled_from_id,
                created_at=appt.created_at,
            )
        )
    return out


@router.get("/patients", response_model=list[AdminPatientSummaryOut])
async def list_admin_patients(
    q: str | None = Query(default=None),
    user: dict = Depends(require_reception_or_supervisor),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Patient).order_by(Patient.created_at.desc()).limit(100)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Patient.full_name.ilike(pattern),
                Patient.mrn.ilike(pattern),
                Patient.phone.ilike(pattern),
            )
        )
    rows = (await db.execute(stmt)).scalars().all()
    return [
        AdminPatientSummaryOut(
            patient_id=p.id,
            full_name=p.full_name,
            masked_mrn=mask_mrn(p.mrn),
            masked_phone=mask_phone(p.phone),
            dob=p.dob,
            preferred_language=p.preferred_language,
        )
        for p in rows
    ]


@router.post("/patients/register", response_model=PatientRegisterResponse, status_code=201)
async def admin_register_patient(
    req: AdminPatientRegisterRequest,
    user: dict = Depends(require_reception_or_supervisor),
    db: AsyncSession = Depends(get_db),
):
    clean_name = req.full_name.strip()
    if len(clean_name) < 2:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Full name is required")
    if req.dob is not None and req.dob > date.today():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Date of birth cannot be in the future",
        )
    norm_phone = _normalize_phone_strict(req.phone)
    existing = (await db.execute(select(Patient).where(Patient.phone == norm_phone))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Patient with this mobile number is already registered",
        )

    mrn = f"MRN-{1000 + secrets.randbelow(9000)}"
    while (await db.execute(select(Patient.id).where(Patient.mrn == mrn))).scalar_one_or_none() is not None:
        mrn = f"MRN-{1000 + secrets.randbelow(9000)}"

    patient = Patient(
        mrn=mrn,
        full_name=clean_name,
        phone=norm_phone,
        dob=req.dob,
        preferred_language=req.preferred_language or "en",
    )
    db.add(patient)
    await db.commit()
    await db.refresh(patient)
    return PatientRegisterResponse(
        patient_id=patient.id,
        full_name=patient.full_name,
        masked_mrn=mask_mrn(patient.mrn),
        masked_phone=mask_phone(patient.phone),
        preferred_language=patient.preferred_language,
        verified=True,
    )


@router.get("/settings", response_model=OperationalSettingsOut)
async def get_operational_settings(user: dict = Depends(require_supervisor)):
    settings = get_settings()
    stored: dict = {}
    try:
        raw = await get_redis().get(_SETTINGS_REDIS_KEY)
        if raw:
            stored = json.loads(raw)
    except Exception:
        pass
    return OperationalSettingsOut(
        hospital_name="Demo Multi-Specialty Hospital",
        timezone=settings.HOSPITAL_TIMEZONE,
        voice_provider=settings.VOICE_PROVIDER,
        llm_model=settings.effective_llm_model,
        embedding_model=settings.EMBEDDING_MODEL,
        livekit_configured=bool(settings.LIVEKIT_URL and settings.LIVEKIT_API_KEY and settings.LIVEKIT_API_SECRET),
        sarvam_configured=bool(settings.SARVAM_API_KEY),
        smallest_configured=bool(settings.SMALLEST_API_KEY),
        twilio_configured=settings.twilio_whatsapp_configured,
        sip_configured=bool(settings.SIP_TRUNK_ID.strip() and settings.NURSE_PHONE.strip()),
        auto_reminders_enabled=bool(stored.get("auto_reminders_enabled", True)),
        emergency_banner=str(stored.get("emergency_banner", "")),
    )


@router.post("/settings", response_model=OperationalSettingsOut)
async def update_operational_settings(
    req: OperationalSettingsUpdate,
    user: dict = Depends(require_supervisor),
):
    payload = {
        "auto_reminders_enabled": req.auto_reminders_enabled,
        "emergency_banner": req.emergency_banner.strip(),
    }
    await get_redis().set(_SETTINGS_REDIS_KEY, json.dumps(payload), ex=30 * 86400)
    return await get_operational_settings(user=user)
