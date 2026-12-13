from __future__ import annotations

import logging
import re
import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.masking import mask_mrn, mask_phone
from app.core.redis_client import (
    create_lookup_token,
    create_verify_token,
    resolve_lookup_token,
    set_call_state,
    verify_patient_token,
)
from app.models import Appointment, Call, Department, Doctor, Patient
from app.schemas.hospital import (
    AppointmentOut,
    PatientLookupPreVerifyResponse,
    PatientRegisterRequest,
    PatientRegisterResponse,
    PatientVerifiedProfile,
    PatientVerifyRequest,
)

router = APIRouter(prefix="/api/v1/patients", tags=["patients"])
logger = logging.getLogger("saarthi.patients")


def _normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10:
        return f"+91{digits}"
    if raw.strip().startswith("+"):
        return f"+{digits}"
    return f"+{digits}" if digits else raw.strip()


async def _find_patient(db: AsyncSession, *, phone: str | None, mrn: str | None) -> Patient | None:
    if phone:
        norm = _normalize_phone(phone)
        pat = (await db.execute(select(Patient).where(Patient.phone == norm))).scalar_one_or_none()
        if pat:
            return pat
        # Fallback match on trailing 10 digits
        tail = re.sub(r"\D", "", phone)[-10:]
        if len(tail) == 10:
            rows = (await db.execute(select(Patient).where(Patient.phone.endswith(tail)))).scalars().all()
            if len(rows) == 1:
                return rows[0]
    if mrn:
        return (await db.execute(select(Patient).where(Patient.mrn == mrn.strip().upper()))).scalar_one_or_none()
    return None


@router.get("/lookup", response_model=PatientLookupPreVerifyResponse | PatientVerifiedProfile)
async def lookup_patient(
    phone: str | None = Query(default=None),
    mrn: str | None = Query(default=None),
    call_id: UUID | None = Query(default=None),
    x_verification_token: str | None = Header(default=None, alias="X-Verification-Token"),
    db: AsyncSession = Depends(get_db),
):
    if not phone and not mrn:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide phone or mrn",
        )

    patient = await _find_patient(db, phone=phone, mrn=mrn)
    logger.info(
        "Patient lookup query phone=%s mrn=%s found=%s",
        mask_phone(phone) if phone else "-",
        mask_mrn(mrn) if mrn else "-",
        patient is not None,
    )
    if patient is None:
        return PatientLookupPreVerifyResponse(
            found=False,
            verified=False,
            verification_required=False,
        )

    # Check if request already carries valid verified identity
    already_verified = False
    if x_verification_token and await verify_patient_token(x_verification_token, patient.id):
        already_verified = True
    elif call_id is not None:
        call = (await db.execute(select(Call).where(Call.id == call_id))).scalar_one_or_none()
        if call and call.is_verified and call.patient_id == patient.id:
            already_verified = True

    if already_verified:
        return PatientVerifiedProfile(
            patient_id=patient.id,
            full_name=patient.full_name,
            masked_mrn=mask_mrn(patient.mrn),
            masked_phone=mask_phone(patient.phone),
            preferred_language=patient.preferred_language,
        )

    # Never disclose full_name, mrn, dob, or phone before identity verification
    lookup_token = await create_lookup_token(patient.id)
    return PatientLookupPreVerifyResponse(
        found=True,
        verified=False,
        verification_required=True,
        lookup_token=lookup_token,
        preferred_language=patient.preferred_language,
    )


@router.post("/verify", response_model=PatientVerifiedProfile)
async def verify_patient(
    req: PatientVerifyRequest,
    db: AsyncSession = Depends(get_db),
):
    patient: Patient | None = None
    if req.lookup_token:
        pat_id = await resolve_lookup_token(req.lookup_token)
        if pat_id:
            patient = (await db.execute(select(Patient).where(Patient.id == pat_id))).scalar_one_or_none()
    if patient is None and (req.phone or req.mrn):
        patient = await _find_patient(db, phone=req.phone, mrn=req.mrn)

    if patient is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found")

    verified_ok = False
    if req.dob is not None and patient.dob is not None and req.dob == patient.dob:
        verified_ok = True
    elif req.full_name and req.full_name.strip().lower() == patient.full_name.strip().lower():
        if req.phone and _normalize_phone(req.phone) == patient.phone:
            verified_ok = True
        elif req.phone_last4 and patient.phone.endswith(req.phone_last4.strip()):
            verified_ok = True

    if not verified_ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Identity verification challenge failed",
        )

    if req.call_id is not None:
        call = (
            await db.execute(select(Call).where(Call.id == req.call_id).with_for_update())
        ).scalar_one_or_none()
        if call is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call not found")
        if call.patient_id is not None and call.patient_id != patient.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Call is already bound to another patient",
            )
        call.patient_id = patient.id
        call.is_verified = True
        call.caller_phone_masked = mask_phone(patient.phone)
        call.extracted_data = {
            **(call.extracted_data or {}),
            "patient": f"Verified · MRN {mask_mrn(patient.mrn)}",
        }
        await db.commit()
        await set_call_state(
            req.call_id,
            {
                "call_id": str(req.call_id),
                "patient_id": str(patient.id),
                "is_verified": True,
                "current_state": call.current_state,
                "is_escalated": call.is_escalated,
            },
        )

    token = await create_verify_token(patient.id)
    logger.info("Verified patient mrn=%s phone=%s", mask_mrn(patient.mrn), mask_phone(patient.phone))
    return PatientVerifiedProfile(
        verification_token=token,
        patient_id=patient.id,
        full_name=patient.full_name,
        masked_mrn=mask_mrn(patient.mrn),
        masked_phone=mask_phone(patient.phone),
        preferred_language=patient.preferred_language,
    )


@router.post("/register", response_model=PatientRegisterResponse, status_code=status.HTTP_201_CREATED)
async def register_patient(
    req: PatientRegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    norm_phone = _normalize_phone(req.phone)
    existing = (await db.execute(select(Patient).where(Patient.phone == norm_phone))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Patient with this phone number is already registered",
        )

    mrn = f"MRN-{1000 + secrets.randbelow(9000)}"
    while (await db.execute(select(Patient.id).where(Patient.mrn == mrn))).scalar_one_or_none() is not None:
        mrn = f"MRN-{1000 + secrets.randbelow(9000)}"

    patient = Patient(
        mrn=mrn,
        full_name=req.full_name.strip(),
        phone=norm_phone,
        dob=req.dob,
        preferred_language=req.preferred_language,
    )
    db.add(patient)
    await db.flush()

    verified_via_call = False
    if req.call_id is not None:
        call = (
            await db.execute(select(Call).where(Call.id == req.call_id).with_for_update())
        ).scalar_one_or_none()
        if call is None:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call not found")
        if call.patient_id is not None and call.patient_id != patient.id:
            await db.rollback()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Call is already bound to another patient",
            )
        call.patient_id = patient.id
        call.is_verified = True
        call.caller_phone_masked = mask_phone(norm_phone)
        call.extracted_data = {
            **(call.extracted_data or {}),
            "patient": f"Verified · MRN {mask_mrn(mrn)}",
        }
        verified_via_call = True

    await db.commit()

    logger.info("Registered patient mrn=%s phone=%s", mask_mrn(mrn), mask_phone(norm_phone))
    return PatientRegisterResponse(
        patient_id=patient.id,
        full_name=patient.full_name,
        masked_mrn=mask_mrn(mrn),
        masked_phone=mask_phone(norm_phone),
        preferred_language=patient.preferred_language,
        verified=verified_via_call,
    )


@router.get("/{patient_id}/appointments", response_model=list[AppointmentOut])
async def list_patient_appointments(
    patient_id: UUID,
    call_id: UUID | None = Query(default=None),
    x_verification_token: str | None = Header(default=None, alias="X-Verification-Token"),
    db: AsyncSession = Depends(get_db),
):
    verified = False
    if x_verification_token and await verify_patient_token(x_verification_token, patient_id):
        verified = True
    elif call_id is not None:
        call = (await db.execute(select(Call).where(Call.id == call_id))).scalar_one_or_none()
        if call and call.is_verified and call.patient_id == patient_id:
            verified = True
    if not verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Identity verification required to view appointments",
        )
    rows = (
        await db.execute(
            select(Appointment)
            .where(Appointment.patient_id == patient_id, Appointment.status == "confirmed")
            .order_by(Appointment.created_at.desc())
        )
    ).scalars().all()
    return [
        AppointmentOut(
            id=a.id,
            patient_id=a.patient_id,
            slot_id=a.slot_id,
            department_id=a.department_id,
            doctor_id=a.doctor_id,
            rescheduled_from_id=a.rescheduled_from_id,
            reason=a.reason,
            status=a.status,
            prep_sent=a.prep_sent,
            reminder_scheduled_at=a.reminder_scheduled_at,
            created_at=a.created_at,
            updated_at=a.updated_at,
        )
        for a in rows
    ]
