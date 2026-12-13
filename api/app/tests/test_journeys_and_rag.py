from __future__ import annotations

import asyncio
import json
from uuid import UUID

import pytest
from sqlalchemy import select, text

from agent.telephony import dial_triage_nurse_sip
from app.core.database import AsyncSessionFactory
from app.core.redis_client import EVENTS_CHANNEL, get_redis
from app.models import Appointment, Escalation, Notification, Patient, Slot, ToolCall


@pytest.mark.asyncio
async def test_journey_a_new_patient_hinglish_ortho_booking_and_whatsapp(
    client, clean_calls, isolated_offline_providers
):
    call_resp = await client.post("/api/v1/calls", json={"caller_phone": "+919876501234", "language": "hinglish"})
    assert call_resp.status_code == 201
    call_id = call_resp.json()["id"]

    t1 = await client.post(
        "/api/v1/agent/turn",
        json={"call_id": call_id, "utterance": "Hello, mujhe knee pain ke liye ortho appointment chahiye.", "language": "hinglish"},
    )
    assert t1.status_code == 200
    assert t1.json()["current_state"] == "VERIFY"

    t2 = await client.post(
        "/api/v1/agent/turn",
        json={"call_id": call_id, "utterance": "Mera naam Priya Menon hai aur mera mobile number 9876501234 hai."},
    )
    assert t2.status_code == 200
    assert t2.json()["current_state"] == "BOOK"
    assert "confirm" in t2.json()["reply"].lower()

    t3 = await client.post(
        "/api/v1/agent/turn",
        json={"call_id": call_id, "utterance": "Haan, book kar do"},
    )
    assert t3.status_code == 200
    b3 = t3.json()
    assert b3["booked_appointment_id"] is not None
    assert b3["whatsapp_status"] == "simulated"
    assert b3["rag_grounded"] is True
    assert "1st Floor, Wing B" in b3["reply"]

    appt_id = UUID(b3["booked_appointment_id"])
    async with AsyncSessionFactory() as db:
        appt = (await db.execute(select(Appointment).where(Appointment.id == appt_id))).scalar_one()
        assert appt.status == "confirmed"
        notifs = (await db.execute(select(Notification).where(Notification.appointment_id == appt_id))).scalars().all()
        assert {n.template_type for n in notifs} == {"booking_confirmation", "t24_reminder"}
        pat_id = appt.patient_id
        slot_id = appt.slot_id

    async with AsyncSessionFactory() as cleanup_db:
        async with cleanup_db.begin():
            await cleanup_db.execute(text("DELETE FROM notifications WHERE appointment_id = :aid"), {"aid": appt_id})
            await cleanup_db.execute(text("DELETE FROM appointments WHERE id = :aid"), {"aid": appt_id})
            await cleanup_db.execute(text("UPDATE slots SET status = 'available' WHERE id = :sid"), {"sid": slot_id})
            await cleanup_db.execute(text("UPDATE calls SET patient_id = NULL WHERE id = :cid"), {"cid": UUID(call_id)})
            await cleanup_db.execute(text("DELETE FROM patients WHERE id = :pid"), {"pid": pat_id})


@pytest.mark.asyncio
async def test_journey_b_returning_telugu_lakshmi_mri_reschedule_and_rag(
    client, clean_calls, isolated_offline_providers
):
    async with AsyncSessionFactory() as db:
        lakshmi = (await db.execute(select(Patient).where(Patient.mrn == "MRN-3108"))).scalar_one()
        orig_appt = (
            await db.execute(
                select(Appointment).where(Appointment.patient_id == lakshmi.id, Appointment.status == "confirmed")
            )
        ).scalar_one()
        orig_slot_id = orig_appt.slot_id

    call_resp = await client.post("/api/v1/calls", json={"caller_phone": "+919849000619", "language": "te"})
    call_id = call_resp.json()["id"]

    t1 = await client.post(
        "/api/v1/agent/turn",
        json={"call_id": call_id, "utterance": "నా MRI appointment వేరే రోజుకి మార్చాలి.", "language": "te"},
    )
    assert t1.status_code == 200
    assert t1.json()["current_state"] == "VERIFY"

    t2 = await client.post(
        "/api/v1/agent/turn",
        json={"call_id": call_id, "utterance": "My name is Lakshmi R., phone 9849000619, dob 1978-06-14"},
    )
    assert t2.status_code == 200
    assert t2.json()["current_state"] == "BOOK"

    t3 = await client.post(
        "/api/v1/agent/turn",
        json={"call_id": call_id, "utterance": "అవును, బుక్ చేయండి"},
    )
    assert t3.status_code == 200
    b3 = t3.json()
    assert b3["booked_appointment_id"] is not None
    assert "4 hours" in b3["reply"]
    assert b3["rag_grounded"] is True

    # Follow-up grounded prep question
    t4 = await client.post(
        "/api/v1/agent/turn",
        json={"call_id": call_id, "utterance": "MRI కి ముందు fasting చేయాలా?"},
    )
    assert t4.status_code == 200
    assert t4.json()["rag_grounded"] is True
    assert "4 hours" in t4.json()["reply"]

    # Out-of-scope question triggers strict non-hallucination handoff
    ungrounded = await client.get("/api/v1/rag/query", params={"q": "What is the hospital CEO personal home address?"})
    assert ungrounded.status_code == 200
    assert ungrounded.json()["grounded"] is False
    assert ungrounded.json()["handoff_required"] is True

    # Verify old slot freed and new appointment linked via rescheduled_from_id, then restore seed
    new_appt_id = UUID(b3["booked_appointment_id"])
    async with AsyncSessionFactory() as db:
        old_appt_row = (await db.execute(select(Appointment).where(Appointment.id == orig_appt.id))).scalar_one()
        new_appt_row = (await db.execute(select(Appointment).where(Appointment.id == new_appt_id))).scalar_one()
        old_slot_row = (await db.execute(select(Slot).where(Slot.id == orig_slot_id))).scalar_one()
        assert old_appt_row.status == "rescheduled"
        assert new_appt_row.rescheduled_from_id == orig_appt.id
        assert old_slot_row.status == "available"
        new_slot_id = new_appt_row.slot_id

    async with AsyncSessionFactory() as cleanup_db:
        async with cleanup_db.begin():
            await cleanup_db.execute(text("DELETE FROM notifications WHERE appointment_id = :aid"), {"aid": new_appt_id})
            await cleanup_db.execute(text("DELETE FROM appointments WHERE id = :aid"), {"aid": new_appt_id})
            await cleanup_db.execute(text("UPDATE appointments SET status = 'confirmed' WHERE id = :oid"), {"oid": orig_appt.id})
            await cleanup_db.execute(text("UPDATE slots SET status = 'booked' WHERE id = :osid"), {"osid": orig_slot_id})
            await cleanup_db.execute(text("UPDATE slots SET status = 'available' WHERE id = :nsid"), {"nsid": new_slot_id})


@pytest.mark.asyncio
async def test_journey_c_urgent_hinglish_r01_escalation_takeover_and_redis_pubsub(client, clean_calls):
    redis = get_redis()
    pubsub = redis.pubsub()
    await pubsub.subscribe(EVENTS_CHANNEL)

    call_resp = await client.post("/api/v1/calls", json={"caller_phone": "+919800000412", "language": "hinglish"})
    call_id = call_resp.json()["id"]

    t1 = await client.post(
        "/api/v1/agent/turn",
        json={"call_id": call_id, "utterance": "Hello, mujhe cardiology mein appointment chahiye, kal ke liye.", "language": "hinglish"},
    )
    assert t1.status_code == 200
    assert t1.json()["escalated"] is False

    t2 = await client.post(
        "/api/v1/agent/turn",
        json={"call_id": call_id, "utterance": "Haan... actually since morning chest mein bahut pressure hai aur pasina aa raha hai."},
    )
    assert t2.status_code == 200
    b2 = t2.json()
    assert b2["escalated"] is True
    assert b2["current_state"] == "ESCALATE"
    assert "108" in b2["reply"]

    async with AsyncSessionFactory() as db:
        esc = (await db.execute(select(Escalation).where(Escalation.call_id == UUID(call_id)))).scalar_one()
        assert esc.rule_id == "R-01"
        assert esc.assigned_nurse_name == "Triage Nurse Priya"
        assert esc.assigned_nurse_ext == "204"
        skipped = (
            await db.execute(
                select(ToolCall).where(ToolCall.call_id == UUID(call_id), ToolCall.skipped_reason == "safety")
            )
        ).scalar_one()
        assert skipped.status_label == "SKIPPED · safety"

    # Supervisor login + Take over call mutes AI agent
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": "supervisor", "password": "change-me-local-dev-only"},
    )
    assert login.status_code == 200
    takeover = await client.post(f"/api/v1/livekit/calls/{call_id}/takeover")
    assert takeover.status_code == 200
    assert takeover.json()["agent_muted"] is True

    # After takeover, AI stops speaking on subsequent caller utterances
    t3 = await client.post(
        "/api/v1/agent/turn",
        json={"call_id": call_id, "utterance": "Okay, okay."},
    )
    assert t3.status_code == 200
    assert t3.json()["agent_muted"] is True
    assert t3.json()["reply"] == ""

    # Verify Redis Pub/Sub received escalation & human_takeover events
    events: list[dict] = []
    for _ in range(20):
        msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.05)
        if msg and msg.get("data"):
            events.append(json.loads(msg["data"]))
    await pubsub.unsubscribe(EVENTS_CHANNEL)
    await pubsub.aclose()
    event_types = {e.get("type") for e in events}
    assert "escalation" in event_types
    assert "human_takeover" in event_types

    # Verify Phase 9 simulated SIP outbound dial fallback
    sip_res = await dial_triage_nurse_sip(room_name=f"saarthi-call-{call_id}")
    assert sip_res.mode == "simulated"
    assert sip_res.status == "simulated"


@pytest.mark.asyncio
async def test_livekit_jwt_minting_and_escalate_takeover_redis_mute(
    client, monkeypatch, clean_calls, isolated_offline_providers
):
    import jwt
    from app.core.config import get_settings

    # Verify simulated mode when LiveKit keys are empty
    c_res = await client.post("/api/v1/calls", json={"caller_phone": "+919800000777", "language": "en"})
    assert c_res.status_code == 201
    call_id = c_res.json()["id"]

    sim_tok = await client.post("/api/v1/livekit/token", json={"role": "patient", "call_id": call_id})
    assert sim_tok.status_code == 200
    assert sim_tok.json()["mode"] == "simulated"

    # Verify real HS256 JWT minting when LIVEKIT_URL / KEY / SECRET are populated
    monkeypatch.setenv("LIVEKIT_URL", "wss://demo.livekit.cloud")
    monkeypatch.setenv("LIVEKIT_API_KEY", "devkey_test")
    monkeypatch.setenv("LIVEKIT_API_SECRET", "secret_test_1234567890abcdef_extra_padding")
    get_settings.cache_clear()
    try:
        lk_tok = await client.post("/api/v1/livekit/token", json={"role": "patient", "call_id": call_id})
        assert lk_tok.status_code == 200
        body = lk_tok.json()
        assert body["mode"] == "livekit"
        assert body["livekit_url"] == "wss://demo.livekit.cloud"
        decoded = jwt.decode(body["token"], "secret_test_1234567890abcdef_extra_padding", algorithms=["HS256"])
        assert decoded["iss"] == "devkey_test"
        assert decoded["video"]["room"] == f"saarthi-call-{call_id}"
        assert decoded["video"]["roomJoin"] is True
        assert decoded["video"]["canPublish"] is True
        assert decoded["video"]["canSubscribe"] is True
    finally:
        monkeypatch.delenv("LIVEKIT_URL", raising=False)
        monkeypatch.delenv("LIVEKIT_API_KEY", raising=False)
        monkeypatch.delenv("LIVEKIT_API_SECRET", raising=False)
        get_settings.cache_clear()

    # Verify /api/v1/escalate/{id}/takeover also sets Redis AI mute flag cleanly
    esc = await client.post(
        "/api/v1/escalate",
        json={
            "call_id": call_id,
            "rule_id": "R-01",
            "matched_symptoms": "chest pain",
            "trigger_type": "Deterministic Red Flag",
            "llm_risk_label": "HIGH",
            "llm_risk_score": 0.95,
            "handoff_summary": "Urgent test escalation",
        },
    )
    assert esc.status_code == 201
    esc_id = esc.json()["id"]

    svc_headers = {"X-Saarthi-Service-Key": get_settings().effective_service_key}
    join_res = await client.post(f"/api/v1/escalate/{esc_id}/takeover", headers=svc_headers)
    assert join_res.status_code == 200
    assert join_res.json()["status"] == "nurse_joined"

    redis = get_redis()
    assert await redis.get(f"saarthi:call:{call_id}:mute") == "1"
