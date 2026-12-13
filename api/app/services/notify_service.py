from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from uuid import UUID

import httpx
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.masking import mask_phone, mask_pii_text
from app.models import Notification

logger = logging.getLogger("saarthi.notify")


def _validate_and_normalize_destination(raw_phone: str) -> str:
    cleaned = raw_phone.strip()
    if cleaned.startswith("whatsapp:"):
        cleaned = cleaned.removeprefix("whatsapp:")
    digits = re.sub(r"\D", "", cleaned)
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    if cleaned.startswith("+") and 10 <= len(digits) <= 15:
        return f"+{digits}"
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return f"+{digits}"
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail="Valid destination phone number (10-digit Indian mobile or +E.164) is required",
    )


async def send_whatsapp_notification(
    db: AsyncSession,
    *,
    patient_id: UUID | None,
    appointment_id: UUID | None,
    recipient_phone: str,
    template_type: str,
    message_body: str,
    scheduled_for: datetime | None = None,
) -> Notification:
    settings = get_settings()
    norm_phone = _validate_and_normalize_destination(recipient_phone)
    recipient_masked = mask_phone(norm_phone)
    safe_body = mask_pii_text(message_body)
    now = datetime.now(timezone.utc)

    delivery_status: str
    provider_sid: str | None = None
    provider_code: str | None = None
    error_detail: str | None = None
    sent_at: datetime | None = None

    if scheduled_for and scheduled_for > now:
        delivery_status = "queued"
        logger.info(
            "Queued WhatsApp notification recipient=%s template=%s scheduled_for=%s",
            recipient_masked,
            template_type,
            scheduled_for.isoformat(),
        )
    elif not settings.twilio_whatsapp_configured:
        delivery_status = "simulated"
        sent_at = now
        logger.info(
            "Simulated WhatsApp notification recipient=%s template=%s body=%s",
            recipient_masked,
            template_type,
            safe_body,
        )
    else:
        url = (
            f"https://api.twilio.com/2010-04-01/Accounts/"
            f"{settings.TWILIO_ACCOUNT_SID}/Messages.json"
        )
        to_val = f"whatsapp:{norm_phone}"
        from_val = (
            settings.TWILIO_WHATSAPP_FROM
            if settings.TWILIO_WHATSAPP_FROM.startswith("whatsapp:")
            else f"whatsapp:{settings.TWILIO_WHATSAPP_FROM}"
        )
        post_data: dict[str, str] = {"From": from_val, "To": to_val}
        if settings.TWILIO_CONTENT_SID.strip():
            post_data["ContentSid"] = settings.TWILIO_CONTENT_SID.strip()
        else:
            post_data["Body"] = message_body

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    url,
                    auth=(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN),
                    data=post_data,
                )
            if resp.status_code in (200, 201):
                resp_json = resp.json()
                delivery_status = "sent"
                provider_sid = resp_json.get("sid")
                sent_at = now
            else:
                delivery_status = "failed"
                try:
                    err_json = resp.json()
                    tw_code = err_json.get("code")
                    tw_msg = str(err_json.get("message") or f"HTTP {resp.status_code}")
                except Exception:
                    tw_code = None
                    tw_msg = f"HTTP {resp.status_code}"
                provider_code = str(tw_code) if tw_code is not None else str(resp.status_code)
                error_detail = mask_pii_text(f"Twilio HTTP {resp.status_code} (code {provider_code}): {tw_msg}")[:400]
                logger.error(
                    "Twilio WhatsApp delivery failed status=%s code=%s recipient=%s",
                    resp.status_code,
                    provider_code,
                    recipient_masked,
                )
        except Exception as exc:
            delivery_status = "failed"
            provider_code = type(exc).__name__
            error_detail = f"Twilio request error: {type(exc).__name__}"
            logger.error(
                "Twilio WhatsApp request exception=%s recipient=%s",
                type(exc).__name__,
                recipient_masked,
            )

    notif = Notification(
        patient_id=patient_id,
        appointment_id=appointment_id,
        channel="whatsapp",
        recipient_masked=recipient_masked,
        template_type=template_type,
        message_body=safe_body,
        delivery_status=delivery_status,
        scheduled_for=scheduled_for,
        sent_at=sent_at,
        provider_sid=provider_sid,
        provider_code=provider_code,
        error_detail=error_detail,
    )
    db.add(notif)
    await db.commit()
    await db.refresh(notif)
    return notif
