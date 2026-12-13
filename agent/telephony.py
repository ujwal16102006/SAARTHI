from __future__ import annotations

import logging
import os
from dataclasses import dataclass

logger = logging.getLogger("saarthi.telephony")


@dataclass(frozen=True)
class SipDialResult:
    mode: str  # livekit_sip | simulated
    room_name: str
    sip_trunk_id: str | None
    status: str


async def dial_triage_nurse_sip(*, room_name: str, nurse_phone: str | None = None) -> SipDialResult:
    """
    Phase 9 LiveKit SIP trunk adapter (Twilio / Exotel).
    Dials NURSE_PHONE into the active LiveKit room via outbound SIP participant when configured;
    falls back safely to a simulated log entry if SIP_TRUNK_ID / LIVEKIT_* keys are absent,
    keeping browser /call web calls 100% functional without telephony.
    """
    trunk_id = os.getenv("SIP_TRUNK_ID", "").strip()
    target_phone = (nurse_phone or os.getenv("NURSE_PHONE", "")).strip()
    lk_url = os.getenv("LIVEKIT_URL", "").strip()
    lk_key = os.getenv("LIVEKIT_API_KEY", "").strip()
    lk_secret = os.getenv("LIVEKIT_API_SECRET", "").strip()

    if not (trunk_id and target_phone and lk_url and lk_key and lk_secret):
        logger.info("Simulated SIP outbound nurse dial room=%s (SIP credentials unconfigured)", room_name)
        return SipDialResult(
            mode="simulated",
            room_name=room_name,
            sip_trunk_id=trunk_id or None,
            status="simulated",
        )

    from livekit import api as lk_api  # pragma: no cover

    async with lk_api.LiveKitAPI(lk_url, lk_key, lk_secret) as client:  # pragma: no cover
        await client.sip.create_sip_participant(
            lk_api.CreateSIPParticipantRequest(
                sip_trunk_id=trunk_id,
                sip_call_to=target_phone,
                room_name=room_name,
                participant_identity="triage-nurse-sip",
                participant_name="Triage Nurse",
            )
        )
    return SipDialResult(
        mode="livekit_sip",
        room_name=room_name,
        sip_trunk_id=trunk_id,
        status="dialing",
    )
