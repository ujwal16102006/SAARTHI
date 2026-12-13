from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.masking import mask_mrn, mask_phone
from app.models import (
    Appointment,
    Call,
    Department,
    Doctor,
    Escalation,
    Notification,
    Patient,
    QueueEntry,
    Slot,
    TranscriptTurn,
)
from app.schemas.hospital import DashboardMetricsOut


async def recompute_call_latency(db: AsyncSession, call_id: UUID) -> tuple[float | None, float | None]:
    row = (
        await db.execute(
            select(
                func.percentile_cont(0.50).within_group(TranscriptTurn.latency_ms),
                func.percentile_cont(0.95).within_group(TranscriptTurn.latency_ms),
            ).where(
                TranscriptTurn.call_id == call_id,
                TranscriptTurn.speaker == "saarthi",
                TranscriptTurn.latency_ms.is_not(None),
            )
        )
    ).one()
    p50 = float(row[0]) if row[0] is not None else None
    p95 = float(row[1]) if row[1] is not None else None
    call = (await db.execute(select(Call).where(Call.id == call_id))).scalar_one_or_none()
    if call is not None:
        call.p50_latency_ms = p50
        call.p95_latency_ms = p95
    return p50, p95


async def _build_operational_snapshot(db: AsyncSession, today_start: datetime) -> dict[str, Any]:
    total_interactions = int((await db.execute(select(func.count(Call.id)))).scalar_one())
    active_calls_count = int(
        (
            await db.execute(
                select(func.count(Call.id)).where(
                    Call.status.in_(("active", "escalating", "human_takeover"))
                )
            )
        ).scalar_one()
    )
    total_appointments = int((await db.execute(select(func.count(Appointment.id)))).scalar_one())
    todays_appointments = int(
        (
            await db.execute(
                select(func.count(Appointment.id)).where(Appointment.created_at >= today_start)
            )
        ).scalar_one()
    )
    status_rows = (
        await db.execute(select(Appointment.status, func.count(Appointment.id)).group_by(Appointment.status))
    ).all()
    status_map = {str(st): int(cnt) for st, cnt in status_rows}
    pending_nurse_alerts = int(
        (
            await db.execute(
                select(func.count(Escalation.id)).where(
                    Escalation.status.in_(("pending", "nurse_joined"))
                )
            )
        ).scalar_one()
    )

    depts = (
        await db.execute(
            select(Department).where(Department.is_active.is_(True)).order_by(Department.code.asc())
        )
    ).scalars().all()
    department_queues: list[dict[str, Any]] = []
    for dept in depts:
        q_stats = (
            await db.execute(
                select(
                    func.count(QueueEntry.id),
                    func.coalesce(func.avg(QueueEntry.estimated_wait_min), 0),
                ).where(QueueEntry.department_id == dept.id, QueueEntry.status == "waiting")
            )
        ).one()
        on_duty_doc = (
            await db.execute(
                select(Doctor).where(Doctor.department_id == dept.id, Doctor.is_on_duty.is_(True)).limit(1)
            )
        ).scalar_one_or_none()
        department_queues.append(
            {
                "department_code": dept.code,
                "department_name": dept.name,
                "waiting_count": int(q_stats[0] or 0),
                "avg_wait_min": int(round(float(q_stats[1] or 0))),
                "dr_on_duty": on_duty_doc.name if on_duty_doc else "Unassigned",
            }
        )

    appt_rows = (
        await db.execute(
            select(Appointment, Patient, Department, Doctor, Slot)
            .join(Patient, Patient.id == Appointment.patient_id)
            .join(Department, Department.id == Appointment.department_id)
            .join(Doctor, Doctor.id == Appointment.doctor_id)
            .join(Slot, Slot.id == Appointment.slot_id)
            .order_by(Appointment.created_at.desc())
            .limit(8)
        )
    ).all()
    recent_appointments = [
        {
            "id": str(appt.id),
            "patient_name": pat.full_name,
            "masked_mrn": mask_mrn(pat.mrn),
            "masked_phone": mask_phone(pat.phone),
            "department_code": dept.code,
            "department_name": dept.name,
            "doctor_name": doc.name,
            "modality": slot.modality,
            "start_time": slot.start_time.isoformat(),
            "status": appt.status,
            "created_at": appt.created_at.isoformat(),
        }
        for appt, pat, dept, doc, slot in appt_rows
    ]

    activity: list[dict[str, Any]] = []
    for ra in recent_appointments[:5]:
        activity.append(
            {
                "kind": "appointment",
                "title": f"{ra['department_name']} ({ra['status']})",
                "detail": f"{ra['patient_name']} · {ra['doctor_name']}",
                "ts": ra["created_at"],
            }
        )
    recent_escs = (
        await db.execute(select(Escalation).order_by(Escalation.summary_sent_at.desc()).limit(4))
    ).scalars().all()
    for esc in recent_escs:
        activity.append(
            {
                "kind": "escalation",
                "title": f"Red Flag {esc.rule_id or 'Urgent'} ({esc.status})",
                "detail": f"{esc.assigned_nurse_name} · {esc.matched_symptoms}",
                "ts": esc.summary_sent_at.isoformat(),
            }
        )
    recent_notifs = (
        await db.execute(select(Notification).order_by(Notification.id.desc()).limit(4))
    ).scalars().all()
    for n in recent_notifs:
        ts_val = n.sent_at or n.scheduled_for or datetime.now(today_start.tzinfo)
        activity.append(
            {
                "kind": "notification",
                "title": f"WhatsApp {n.template_type} ({n.delivery_status})",
                "detail": n.recipient_masked,
                "ts": ts_val.isoformat(),
            }
        )
    activity.sort(key=lambda item: item["ts"], reverse=True)

    return {
        "total_interactions": total_interactions,
        "active_calls_count": active_calls_count,
        "total_appointments": total_appointments,
        "todays_appointments": todays_appointments,
        "confirmed_appointments": status_map.get("confirmed", 0),
        "rescheduled_appointments": status_map.get("rescheduled", 0),
        "cancelled_appointments": status_map.get("cancelled", 0),
        "pending_nurse_alerts": pending_nurse_alerts,
        "department_queues": department_queues,
        "recent_appointments": recent_appointments,
        "recent_activity": activity[:10],
    }


async def compute_dashboard_metrics(db: AsyncSession) -> DashboardMetricsOut:
    settings = get_settings()
    tz = ZoneInfo(settings.HOSPITAL_TIMEZONE)
    today_start = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0)

    calls_today = int(
        (
            await db.execute(
                select(func.count(Call.id)).where(Call.started_at >= today_start)
            )
        ).scalar_one()
    )
    ops = await _build_operational_snapshot(db, today_start)

    if calls_today == 0:
        return DashboardMetricsOut(
            live_calls=None,
            calls_today=None,
            escalations_today=None,
            p50_response_latency_ms=None,
            p95_response_latency_ms=None,
            sample_count=0,
            **ops,
        )

    live_calls = ops["active_calls_count"]
    escalations_today = int(
        (
            await db.execute(
                select(func.count(Escalation.id)).where(Escalation.summary_sent_at >= today_start)
            )
        ).scalar_one()
    )

    pct_row = (
        await db.execute(
            text(
                """
                SELECT
                    PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY t.latency_ms) AS p50_ms,
                    PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY t.latency_ms) AS p95_ms,
                    COUNT(t.latency_ms) AS sample_count
                FROM transcript_turns t
                JOIN calls c ON c.id = t.call_id
                WHERE t.speaker = 'saarthi'
                  AND t.latency_ms IS NOT NULL
                  AND c.started_at >= :today_start
                """
            ),
            {"today_start": today_start},
        )
    ).one()

    p50_ms = float(pct_row.p50_ms) if pct_row.p50_ms is not None else None
    p95_ms = float(pct_row.p95_ms) if pct_row.p95_ms is not None else None
    sample_count = int(pct_row.sample_count or 0)

    return DashboardMetricsOut(
        live_calls=live_calls,
        calls_today=calls_today,
        escalations_today=escalations_today,
        p50_response_latency_ms=p50_ms,
        p95_response_latency_ms=p95_ms,
        sample_count=sample_count,
        **ops,
    )
