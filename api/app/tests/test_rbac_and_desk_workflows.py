from __future__ import annotations

from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text

from app.core.database import AsyncSessionFactory
from app.models import Appointment, Call, Escalation, Patient, Slot


@pytest.mark.asyncio
async def test_multi_role_rbac_login_logout_and_backend_authorization(
    client: AsyncClient, clean_calls
):
    # Invalid login -> 401
    bad = await client.post(
        "/api/v1/auth/login",
        json={"username": "receptionist", "password": "wrong-password"},
    )
    assert bad.status_code == 401

    # Unauthenticated staff endpoints -> 401
    assert (await client.get("/api/v1/auth/me")).status_code == 401
    assert (await client.get("/api/v1/admin/patients")).status_code == 401
    assert (await client.get("/api/v1/admin/appointments")).status_code == 401
    assert (await client.get("/api/v1/admin/settings")).status_code == 401
    assert (await client.get("/api/v1/rag/documents")).status_code == 401

    # 1. Receptionist login redirects to /reception and enforces nurse/settings restrictions
    rec_login = await client.post(
        "/api/v1/auth/login",
        json={"username": "receptionist", "password": "receptionist-demo-local"},
    )
    assert rec_login.status_code == 200
    assert rec_login.json()["role"] == "receptionist"
    assert rec_login.json()["redirect_to"] == "/reception"

    assert (await client.get("/api/v1/admin/patients")).status_code == 200
    assert (await client.get("/api/v1/admin/appointments")).status_code == 200
    assert (await client.get("/api/v1/rag/documents")).status_code == 200
    assert (await client.get("/api/v1/admin/settings")).status_code == 403

    c_resp = await client.post("/api/v1/calls", json={"caller_phone": "+919800000412", "language": "en"})
    call_id = c_resp.json()["id"]
    # Receptionist cannot take over audio call or mint nurse token
    assert (await client.post(f"/api/v1/livekit/calls/{call_id}/takeover")).status_code == 403
    assert (
        await client.post("/api/v1/livekit/token", json={"role": "nurse", "call_id": call_id})
    ).status_code == 403

    # Logout clears cookie
    assert (await client.post("/api/v1/auth/logout")).status_code == 200
    assert (await client.get("/api/v1/auth/me")).status_code == 401

    # 2. Nurse login redirects to /nurse and enforces receptionist/admin blocks
    nurse_login = await client.post(
        "/api/v1/auth/login",
        json={"username": "nurse", "password": "nurse-demo-local"},
    )
    assert nurse_login.status_code == 200
    assert nurse_login.json()["role"] == "nurse"
    assert nurse_login.json()["redirect_to"] == "/nurse"

    assert (await client.get("/api/v1/admin/patients")).status_code == 403
    assert (await client.get("/api/v1/admin/settings")).status_code == 403

    # Nurse can escalate-takeover & resolve
    esc_resp = await client.post(
        "/api/v1/escalate",
        json={
            "call_id": call_id,
            "rule_id": "R-01",
            "matched_symptoms": "chest pain",
            "handoff_summary": "Nurse RBAC escalation test",
        },
    )
    assert esc_resp.status_code == 201
    esc_id = esc_resp.json()["id"]

    take = await client.post(f"/api/v1/livekit/calls/{call_id}/takeover")
    assert take.status_code == 200
    assert take.json()["agent_muted"] is True

    resolved = await client.post(f"/api/v1/escalate/{esc_id}/resolve")
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"

    # 3. Supervisor login can access operational settings & update flags cleanly
    sup_login = await client.post(
        "/api/v1/auth/login",
        json={"username": "supervisor", "password": "change-me-local-dev-only"},
    )
    assert sup_login.status_code == 200
    assert sup_login.json()["redirect_to"] == "/"
    ops_get = await client.get("/api/v1/admin/settings")
    assert ops_get.status_code == 200
    assert ops_get.json()["hospital_name"] == "Demo Multi-Specialty Hospital"
    ops_set = await client.post(
        "/api/v1/admin/settings",
        json={"auto_reminders_enabled": True, "emergency_banner": "ICU backup desk online"},
    )
    assert ops_set.status_code == 200
    assert ops_set.json()["emergency_banner"] == "ICU backup desk online"
    client.cookies.clear()


@pytest.mark.asyncio
async def test_reception_register_book_reschedule_cancel_lifecycle(
    client: AsyncClient, clean_calls
):
    await client.post(
        "/api/v1/auth/login",
        json={"username": "receptionist", "password": "receptionist-demo-local"},
    )

    # Validation checks: invalid phone -> 422, future DOB -> 422
    bad_phone = await client.post(
        "/api/v1/admin/patients/register",
        json={"full_name": "Test Caller", "phone": "12345", "preferred_language": "en"},
    )
    assert bad_phone.status_code == 422

    bad_dob = await client.post(
        "/api/v1/admin/patients/register",
        json={
            "full_name": "Test Caller",
            "phone": "+919876509988",
            "dob": "2099-01-01",
            "preferred_language": "en",
        },
    )
    assert bad_dob.status_code == 422

    # Valid registration
    reg = await client.post(
        "/api/v1/admin/patients/register",
        json={
            "full_name": "Meera Nair",
            "phone": "9876509988",
            "dob": "1992-05-10",
            "preferred_language": "en",
        },
    )
    assert reg.status_code == 201
    pat_id = UUID(reg.json()["patient_id"])

    # Duplicate phone rejected with 409
    dup = await client.post(
        "/api/v1/admin/patients/register",
        json={"full_name": "Meera Duplicate", "phone": "+919876509988", "preferred_language": "en"},
    )
    assert dup.status_code == 409

    # Pick two ORTHO slots
    ortho_slots = (await client.get("/api/v1/slots?department=ORTHO&only_available=true")).json()
    assert len(ortho_slots) >= 2
    slot1_id = UUID(ortho_slots[0]["id"])
    slot2_id = UUID(ortho_slots[1]["id"])

    # Book slot 1
    booked = await client.post(
        "/api/v1/admin/slots/book",
        json={"patient_id": str(pat_id), "slot_id": str(slot1_id), "reason": "Knee consultation"},
    )
    assert booked.status_code == 201
    appt1_id = UUID(booked.json()["id"])

    # Duplicate double booking of slot 1 fails cleanly (409)
    double_book = await client.post(
        "/api/v1/admin/slots/book",
        json={"patient_id": str(pat_id), "slot_id": str(slot1_id), "reason": "Duplicate"},
    )
    assert double_book.status_code == 409

    # Reschedule to slot 2 frees slot 1
    resched = await client.post(
        "/api/v1/admin/slots/reschedule",
        json={
            "patient_id": str(pat_id),
            "appointment_id": str(appt1_id),
            "new_slot_id": str(slot2_id),
            "reason": "Earlier morning preferred",
        },
    )
    assert resched.status_code == 200
    appt2_id = UUID(resched.json()["id"])
    assert resched.json()["rescheduled_from_id"] == str(appt1_id)

    # Cancel appt2 frees slot 2
    cancelled = await client.post(
        "/api/v1/admin/slots/cancel",
        json={"appointment_id": str(appt2_id), "reason": "Patient requested cancellation"},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    async with AsyncSessionFactory() as db:
        s1 = (await db.execute(select(Slot).where(Slot.id == slot1_id))).scalar_one()
        s2 = (await db.execute(select(Slot).where(Slot.id == slot2_id))).scalar_one()
        assert s1.status == "available"
        assert s2.status == "available"

    # Cleanup synthetic test patient & appointments
    async with AsyncSessionFactory() as cleanup_db:
        async with cleanup_db.begin():
            await cleanup_db.execute(text("DELETE FROM appointments WHERE patient_id = :pid"), {"pid": pat_id})
            await cleanup_db.execute(text("DELETE FROM patients WHERE id = :pid"), {"pid": pat_id})
    client.cookies.clear()


@pytest.mark.asyncio
async def test_agent_select_confirm_end_and_whatsapp_consent(
    client: AsyncClient, clean_calls, isolated_offline_providers
):
    from app.core.config import get_settings

    svc_headers = {"X-Saarthi-Service-Key": get_settings().effective_service_key}
    # WhatsApp consent enforcement + phone validation
    no_consent = await client.post(
        "/api/v1/notify/whatsapp",
        headers=svc_headers,
        json={
            "recipient_phone": "+919800000412",
            "template_type": "booking_confirmation",
            "message_body": "Test confirmation",
            "consent_confirmed": False,
        },
    )
    assert no_consent.status_code == 400

    bad_dest = await client.post(
        "/api/v1/notify/whatsapp",
        headers=svc_headers,
        json={
            "recipient_phone": "123",
            "template_type": "booking_confirmation",
            "message_body": "Test confirmation",
            "consent_confirmed": True,
        },
    )
    assert bad_dest.status_code == 422

    # Interactive /call select-slot + confirm-pending + end_call flow
    c_resp = await client.post("/api/v1/calls", json={"caller_phone": "+919800000412", "language": "hinglish"})
    call_id = c_resp.json()["id"]

    t1 = await client.post(
        "/api/v1/agent/turn",
        json={"call_id": call_id, "utterance": "My name is Rohan S., phone 9800000412, need ortho appointment", "language": "hinglish"},
    )
    assert t1.status_code == 200
    slots = t1.json()["available_slots"]
    assert len(slots) >= 1
    chosen_slot_id = slots[0]["slot_id"]

    sel = await client.post(
        "/api/v1/agent/select-slot",
        json={"call_id": call_id, "slot_id": chosen_slot_id},
    )
    assert sel.status_code == 200
    assert sel.json()["pending_slot"]["slot_id"] == chosen_slot_id

    conf = await client.post(
        "/api/v1/agent/confirm-pending",
        json={"call_id": call_id, "slot_id": chosen_slot_id},
    )
    assert conf.status_code == 200
    assert conf.json()["booked_appointment_id"] is not None
    appt_id = UUID(conf.json()["booked_appointment_id"])

    end_res = await client.post(f"/api/v1/calls/{call_id}/end")
    assert end_res.status_code == 200
    assert end_res.json()["status"] == "ended"
    assert end_res.json()["ended_at"] is not None

    async with AsyncSessionFactory() as cleanup_db:
        async with cleanup_db.begin():
            await cleanup_db.execute(text("DELETE FROM notifications WHERE appointment_id = :aid"), {"aid": appt_id})
            await cleanup_db.execute(text("DELETE FROM appointments WHERE id = :aid"), {"aid": appt_id})
            await cleanup_db.execute(text("UPDATE slots SET status = 'available' WHERE id = :sid"), {"sid": UUID(chosen_slot_id)})
