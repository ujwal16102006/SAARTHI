from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.masking import mask_mrn, mask_phone
from app.core.redis_client import verify_patient_token
from app.models import BillingReport, Call, Patient
from app.schemas.hospital import BillingReportItem, BillingReportsOut

router = APIRouter(prefix="/api/v1/billing-reports", tags=["billing-reports"])


@router.get("/{patient_id}", response_model=BillingReportsOut)
async def get_patient_billing_reports(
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
            detail="Identity verification required before accessing billing or report records",
        )

    patient = (await db.execute(select(Patient).where(Patient.id == patient_id))).scalar_one_or_none()
    if patient is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found")

    items = (
        await db.execute(
            select(BillingReport)
            .where(BillingReport.patient_id == patient_id)
            .order_by(BillingReport.issued_at.desc())
        )
    ).scalars().all()

    return BillingReportsOut(
        patient_id=patient.id,
        masked_mrn=mask_mrn(patient.mrn),
        masked_phone=mask_phone(patient.phone),
        items=[
            BillingReportItem(
                id=row.id,
                record_type=row.record_type,
                title=row.title,
                status=row.status,
                amount_inr=row.amount_inr,
                summary=row.summary,
                issued_at=row.issued_at,
            )
            for row in items
        ],
    )
