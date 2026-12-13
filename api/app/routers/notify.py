from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import require_any_staff_or_service
from app.models import Notification
from app.schemas.hospital import NotificationOut, WhatsAppNotifyRequest
from app.services.notify_service import send_whatsapp_notification

router = APIRouter(prefix="/api/v1/notify", tags=["notify"])


def _to_out(n: Notification) -> NotificationOut:
    return NotificationOut(
        id=n.id,
        patient_id=n.patient_id,
        appointment_id=n.appointment_id,
        channel=n.channel,
        recipient_masked=n.recipient_masked,
        template_type=n.template_type,
        message_body=n.message_body,
        delivery_status=n.delivery_status,
        scheduled_for=n.scheduled_for,
        sent_at=n.sent_at,
        provider_sid=n.provider_sid,
        provider_code=n.provider_code,
        error_detail=n.error_detail,
    )


@router.post("/whatsapp", response_model=NotificationOut, status_code=status.HTTP_201_CREATED)
async def notify_whatsapp(
    req: WhatsAppNotifyRequest,
    _actor: dict = Depends(require_any_staff_or_service),
    db: AsyncSession = Depends(get_db),
):
    if not req.consent_confirmed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Patient WhatsApp notification consent is required",
        )
    notif = await send_whatsapp_notification(
        db,
        patient_id=req.patient_id,
        appointment_id=req.appointment_id,
        recipient_phone=req.recipient_phone,
        template_type=req.template_type,
        message_body=req.message_body,
        scheduled_for=req.scheduled_for,
    )
    return _to_out(notif)


@router.get("/logs", response_model=list[NotificationOut])
async def get_notification_logs(
    _actor: dict = Depends(require_any_staff_or_service),
    db: AsyncSession = Depends(get_db),
):
    rows = (await db.execute(select(Notification).order_by(Notification.id.desc()).limit(100))).scalars().all()
    return [_to_out(n) for n in rows]
