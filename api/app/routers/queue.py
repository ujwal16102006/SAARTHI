from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import require_reception_supervisor_or_service
from app.models import Department, Doctor, QueueEntry
from app.schemas.hospital import QueueCheckinRequest, QueueSummaryOut

router = APIRouter(prefix="/api/v1/queue", tags=["queue"])


async def _build_queue_summary(db: AsyncSession, dept: Department) -> QueueSummaryOut:
    stats = (
        await db.execute(
            select(
                func.count(QueueEntry.id),
                func.coalesce(func.avg(QueueEntry.estimated_wait_min), 0),
            ).where(QueueEntry.department_id == dept.id, QueueEntry.status == "waiting")
        )
    ).one()
    doc = (
        await db.execute(
            select(Doctor).where(Doctor.department_id == dept.id, Doctor.is_on_duty.is_(True)).limit(1)
        )
    ).scalar_one_or_none()
    return QueueSummaryOut(
        department_code=dept.code,
        department_name=dept.name,
        waiting_count=int(stats[0] or 0),
        avg_wait_min=int(round(float(stats[1] or 0))),
        dr_on_duty=doc.name if doc else "Unassigned",
    )


@router.get("", response_model=QueueSummaryOut)
async def get_queue_summary(
    department: str = Query(default="CARDIO"),
    db: AsyncSession = Depends(get_db),
):
    dept = (
        await db.execute(select(Department).where(Department.code == department.strip().upper()))
    ).scalar_one_or_none()
    if dept is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found")
    return await _build_queue_summary(db, dept)


@router.post("/checkin", response_model=QueueSummaryOut, status_code=201)
async def checkin_queue(
    req: QueueCheckinRequest,
    _actor: dict = Depends(require_reception_supervisor_or_service),
    db: AsyncSession = Depends(get_db),
):
    dept = (
        await db.execute(select(Department).where(Department.code == req.department_code.strip().upper()))
    ).scalar_one_or_none()
    if dept is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found")

    doc = (
        await db.execute(
            select(Doctor).where(Doctor.department_id == dept.id, Doctor.is_on_duty.is_(True)).limit(1)
        )
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="No doctor on duty")

    db.add(
        QueueEntry(
            department_id=dept.id,
            doctor_id=doc.id,
            patient_id=req.patient_id,
            status="waiting",
            estimated_wait_min=req.estimated_wait_min,
        )
    )
    await db.commit()
    return await _build_queue_summary(db, dept)
