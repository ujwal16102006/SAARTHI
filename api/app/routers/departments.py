from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models import Department
from app.schemas.hospital import DepartmentOut, DoctorOut

router = APIRouter(prefix="/api/v1/departments", tags=["departments"])


def _to_out(dept: Department) -> DepartmentOut:
    return DepartmentOut(
        id=dept.id,
        code=dept.code,
        name=dept.name,
        floor_directions=dept.floor_directions,
        is_active=dept.is_active,
        doctors=[
            DoctorOut(
                id=d.id,
                name=d.name,
                specialization=d.specialization,
                is_on_duty=d.is_on_duty,
                extension=d.extension,
            )
            for d in dept.doctors
        ],
    )


@router.get("", response_model=list[DepartmentOut])
async def list_departments(db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(select(Department).where(Department.is_active.is_(True)).order_by(Department.code))
    ).scalars().all()
    return [_to_out(d) for d in rows]


@router.get("/{code}", response_model=DepartmentOut)
async def get_department(code: str, db: AsyncSession = Depends(get_db)):
    dept = (
        await db.execute(select(Department).where(Department.code == code.strip().upper()))
    ).scalar_one_or_none()
    if dept is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Department not found")
    return _to_out(dept)
