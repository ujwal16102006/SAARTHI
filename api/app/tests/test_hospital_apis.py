from __future__ import annotations

import asyncio
import logging
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text

from app.core.database import AsyncSessionFactory
from app.core.security import create_session_token
from app.models import Appointment, Call, Escalation, Patient, Slot, ToolCall
from app.seed import seed_database


async def _create_verified_confirmed_call(
    client: AsyncClient,
    *,
    patient_id: UUID,
    slot_id: UUID,
    patient_name: str = "Rohan S.",
    department: str = "Cardiology",
    doctor: str = "Dr. S. Rao",
) -> UUID:
    create_resp = await client.post(
        "/api/v1/calls",
        json={"caller_phone": "+919800000412", "language": "hinglish"},
    )
    assert create_resp.status_code == 201
    call_id = UUID(create_resp.json()["id"])

    verify_resp = await client.post(
        "/api/v1/patients/verify",
        json={
            "phone": "+919800000412",
            "full_name": patient_name,
            "call_id": str(call_id),
        },
    )
    assert verify_resp.status_code == 200

    confirm_resp = await client.post(
        f"/api/v1/calls/{call_id}/confirm",
        json={
            "patient_name": patient_name,
            "department": department,
            "doctor": doctor,
            "slot_id": str(slot_id),
            "slot_time_display": "Tomorrow 10:00 AM",
            "caller_confirmed": True,
        },
    )
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["booking_confirmed"] is True
    return call_id


async def _get_available_slots(client: AsyncClient, department: str = "ORTHO") -> list[dict]:
    resp = await client.get(f"/api/v1/slots?department={department}&only_available=true")
    assert resp.status_code == 200
    return resp.json()


async def _get_patient_by_mrn(mrn: str) -> Patient:
    async with AsyncSessionFactory() as db:
        pat = (await db.execute(select(Patient).where(Patient.mrn == mrn))).scalar_one()
        return pat


@pytest.mark.asyncio
async def test_health_and_openapi_docs(client: AsyncClient):
    health = await client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body == {
        "status": "ok",
        "postgres": "ok",
        "pgvector": "ok",
        "redis": "ok",
    }
    docs = await client.get("/docs")
    assert docs.status_code == 200


@pytest.mark.asyncio
async def test_seed_idempotency(client: AsyncClient):
    async with AsyncSessionFactory() as db:
        await seed_database(db)
        pat_before = (await db.execute(text("SELECT COUNT(*) FROM patients"))).scalar_one()
        q_before = (await db.execute(text("SELECT COUNT(*) FROM queue_entries"))).scalar_one()
        await seed_database(db)
        pat_count = (await db.execute(text("SELECT COUNT(*) FROM patients"))).scalar_one()
        q_after = (await db.execute(text("SELECT COUNT(*) FROM queue_entries"))).scalar_one()
        dept_count = (await db.execute(text("SELECT COUNT(*) FROM departments"))).scalar_one()
        assert pat_count == pat_before >= 3
        assert q_after == q_before >= 14
        assert dept_count == 4

    q_resp = await client.get("/api/v1/queue?department=CARDIO")
    assert q_resp.status_code == 200
    q = q_resp.json()
    assert q["waiting_count"] >= 14
    assert q["avg_wait_min"] == 22
    assert q["dr_on_duty"] == "Dr. S. Rao"


@pytest.mark.asyncio
async def test_patient_lookup_privacy_verify_and_register(client: AsyncClient, caplog, clean_calls):
    caplog.set_level(logging.INFO)

    # Pre-verification lookup MUST NOT leak full_name, mrn, dob, phone, or patient_id
    lookup = await client.get("/api/v1/patients/lookup", params={"phone": "+919849000619"})
    assert lookup.status_code == 200
    data = lookup.json()
    assert data["found"] is True
    assert data["verified"] is False
    assert data["verification_required"] is True
    assert data["preferred_language"] == "te"
    assert data["lookup_token"]
    for sensitive_key in ("full_name", "mrn", "masked_mrn", "dob", "phone", "masked_phone", "patient_id"):
        assert sensitive_key not in data

    # Wrong DOB fails verification
    bad_verify = await client.post(
        "/api/v1/patients/verify",
        json={"lookup_token": data["lookup_token"], "dob": "1999-01-01"},
    )
    assert bad_verify.status_code == 401

    # Valid DOB succeeds and unlocks masked profile
    good_verify = await client.post(
        "/api/v1/patients/verify",
        json={"lookup_token": data["lookup_token"], "dob": "1978-06-14"},
    )
    assert good_verify.status_code == 200
    v_data = good_verify.json()
    assert v_data["verified"] is True
    assert v_data["full_name"] == "Lakshmi R."
    assert v_data["masked_mrn"] == "••3108"
    assert v_data["masked_phone"] == "+91 98•• ••• 619"
    assert v_data["verification_token"]

    # Register new patient & duplicate phone rejection
    call_resp = await client.post("/api/v1/calls", json={"caller_phone": "+919876543210", "language": "hinglish"})
    call_id = call_resp.json()["id"]
    reg = await client.post(
        "/api/v1/patients/register",
        json={
            "full_name": "Asha Nair",
            "phone": "+919876543210",
            "preferred_language": "hinglish",
            "call_id": call_id,
        },
    )
    assert reg.status_code == 201
    assert reg.json()["masked_phone"] == "+91 98•• ••• 210"
    assert reg.json()["verified"] is True

    dup = await client.post(
        "/api/v1/patients/register",
        json={"full_name": "Asha Dup", "phone": "+919876543210", "preferred_language": "en"},
    )
    assert dup.status_code == 409

    # Cleanup registered test patient & assert server logs contain zero raw phone numbers
    async with AsyncSessionFactory() as db:
        async with db.begin():
            await db.execute(text("UPDATE calls SET patient_id = NULL WHERE id = :cid"), {"cid": call_id})
            await db.execute(text("DELETE FROM patients WHERE phone = '+919876543210'"))
    server_logs = "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
    assert "9849000619" not in server_logs
    assert "9876543210" not in server_logs
    assert "MRN-3108" not in server_logs


@pytest.mark.asyncio
async def test_departments_and_queue_checkin(client: AsyncClient):
    depts = await client.get("/api/v1/departments")
    assert depts.status_code == 200
    codes = {d["code"] for d in depts.json()}
    assert codes == {"CARDIO", "ORTHO", "RAD", "GEN_MED"}

    cardio = await client.get("/api/v1/departments/CARDIO")
    assert cardio.status_code == 200
    assert any(doc["name"] == "Dr. S. Rao" for doc in cardio.json()["doctors"])

    missing = await client.get("/api/v1/departments/UNKNOWN")
    assert missing.status_code == 404

    from app.core.config import get_settings

    svc_headers = {"X-Saarthi-Service-Key": get_settings().effective_service_key}
    # Check-in to ORTHO queue
    checkin = await client.post(
        "/api/v1/queue/checkin",
        headers=svc_headers,
        json={"department_code": "ORTHO", "estimated_wait_min": 15},
    )
    assert checkin.status_code == 201
    assert checkin.json()["waiting_count"] >= 1
    async with AsyncSessionFactory() as db:
        async with db.begin():
            await db.execute(
                text("DELETE FROM queue_entries WHERE department_id = (SELECT id FROM departments WHERE code = 'ORTHO')")
            )


@pytest.mark.asyncio
async def test_billing_reports_identity_gate(client: AsyncClient, clean_calls):
    arif = await _get_patient_by_mrn("MRN-2205")

    # Unverified request must be rejected with 403
    unauth = await client.get(f"/api/v1/billing-reports/{arif.id}")
    assert unauth.status_code == 403

    # Verify via DOB
    verify = await client.post(
        "/api/v1/patients/verify",
        json={"phone": "+919811000884", "dob": "1985-11-03"},
    )
    assert verify.status_code == 200
    token = verify.json()["verification_token"]

    authed = await client.get(
        f"/api/v1/billing-reports/{arif.id}",
        headers={"X-Verification-Token": token},
    )
    assert authed.status_code == 200
    body = authed.json()
    assert body["masked_mrn"] == "••2205"
    assert body["masked_phone"] == "+91 98•• ••• 884"
    assert len(body["items"]) >= 1


@pytest.mark.asyncio
async def test_booking_and_reschedule_mandatory_security_guards(client: AsyncClient, clean_calls):
    rohan = await _get_patient_by_mrn("MRN-4471")
    arif = await _get_patient_by_mrn("MRN-2205")
    lakshmi = await _get_patient_by_mrn("MRN-3108")
    ortho_slots = await _get_available_slots(client, "ORTHO")
    rad_slots = await _get_available_slots(client, "RAD")
    slot_id = UUID(ortho_slots[0]["id"])
    new_rad_slot_id = UUID(rad_slots[0]["id"])

    async with AsyncSessionFactory() as db:
        lakshmi_appt = (
            await db.execute(
                select(Appointment).where(Appointment.patient_id == lakshmi.id, Appointment.status == "confirmed")
            )
        ).scalar_one()

    # 1. Missing call_id -> 422
    no_call_book = await client.post(
        "/api/v1/slots/book",
        json={"patient_id": str(rohan.id), "slot_id": str(slot_id), "reason": "Knee pain"},
    )
    assert no_call_book.status_code == 422
    no_call_resched = await client.post(
        "/api/v1/slots/reschedule",
        json={
            "patient_id": str(lakshmi.id),
            "appointment_id": str(lakshmi_appt.id),
            "new_slot_id": str(new_rad_slot_id),
        },
    )
    assert no_call_resched.status_code == 422

    # 2. Unknown call_id -> 404
    unknown_book = await client.post(
        "/api/v1/slots/book",
        json={"call_id": str(uuid4()), "patient_id": str(rohan.id), "slot_id": str(slot_id)},
    )
    assert unknown_book.status_code == 404

    # 3. Unverified call (is_verified == False) -> 403 on BOTH book and reschedule
    c_unver = (await client.post("/api/v1/calls", json={"caller_phone": "+919800000412"})).json()["id"]
    unver_book = await client.post(
        "/api/v1/slots/book",
        json={"call_id": c_unver, "patient_id": str(rohan.id), "slot_id": str(slot_id)},
    )
    assert unver_book.status_code == 403
    unver_resched = await client.post(
        "/api/v1/slots/reschedule",
        json={
            "call_id": c_unver,
            "patient_id": str(lakshmi.id),
            "appointment_id": str(lakshmi_appt.id),
            "new_slot_id": str(new_rad_slot_id),
        },
    )
    assert unver_resched.status_code == 403

    # 4. Verified call bound to Rohan, attempting to book/reschedule for Arif/Lakshmi (patient_id mismatch) -> 403
    await client.post(
        "/api/v1/patients/verify",
        json={"phone": "+919800000412", "dob": "1981-02-19", "call_id": c_unver},
    )
    mismatch_book = await client.post(
        "/api/v1/slots/book",
        json={"call_id": c_unver, "patient_id": str(arif.id), "slot_id": str(slot_id)},
    )
    assert mismatch_book.status_code == 403
    mismatch_resched = await client.post(
        "/api/v1/slots/reschedule",
        json={
            "call_id": c_unver,
            "patient_id": str(lakshmi.id),
            "appointment_id": str(lakshmi_appt.id),
            "new_slot_id": str(new_rad_slot_id),
        },
    )
    assert mismatch_resched.status_code == 403

    # 5. Verified & patient-matched call WITHOUT recorded confirmation -> 409
    unconf_book = await client.post(
        "/api/v1/slots/book",
        json={"call_id": c_unver, "patient_id": str(rohan.id), "slot_id": str(slot_id)},
    )
    assert unconf_book.status_code == 409

    # Confirmation recorded for DIFFERENT slot -> 409
    other_slot_id = UUID(ortho_slots[1]["id"])
    await client.post(
        f"/api/v1/calls/{c_unver}/confirm",
        json={
            "patient_name": "Rohan S.",
            "department": "Orthopedics",
            "doctor": "Dr. K. Verma",
            "slot_id": str(other_slot_id),
            "slot_time_display": "Tomorrow 10:00 AM",
            "caller_confirmed": True,
        },
    )
    wrong_slot_book = await client.post(
        "/api/v1/slots/book",
        json={"call_id": c_unver, "patient_id": str(rohan.id), "slot_id": str(slot_id)},
    )
    assert wrong_slot_book.status_code == 409

    # Verify slots were NEVER mutated by any rejected call
    async with AsyncSessionFactory() as db:
        slot_row = (await db.execute(select(Slot).where(Slot.id == slot_id))).scalar_one()
        rad_row = (await db.execute(select(Slot).where(Slot.id == new_rad_slot_id))).scalar_one()
        assert slot_row.status == "available"
        assert rad_row.status == "available"

    # Also test unconfirmed reschedule for Lakshmi
    c_lak = (await client.post("/api/v1/calls", json={"caller_phone": "+919849000619", "language": "te"})).json()["id"]
    await client.post(
        "/api/v1/patients/verify",
        json={"phone": "+919849000619", "dob": "1978-06-14", "call_id": c_lak},
    )
    unconf_resched = await client.post(
        "/api/v1/slots/reschedule",
        json={
            "call_id": c_lak,
            "patient_id": str(lakshmi.id),
            "appointment_id": str(lakshmi_appt.id),
            "new_slot_id": str(new_rad_slot_id),
        },
    )
    assert unconf_resched.status_code == 409
    async with AsyncSessionFactory() as db:
        appt_after = (await db.execute(select(Appointment).where(Appointment.id == lakshmi_appt.id))).scalar_one()
        old_slot_after = (await db.execute(select(Slot).where(Slot.id == lakshmi_appt.slot_id))).scalar_one()
        new_slot_after = (await db.execute(select(Slot).where(Slot.id == new_rad_slot_id))).scalar_one()
        assert appt_after.status == "confirmed"
        assert old_slot_after.status == "booked"
        assert new_slot_after.status == "available"


@pytest.mark.asyncio
async def test_concurrent_no_double_booking_and_atomic_reschedule(client: AsyncClient, clean_calls):
    rohan = await _get_patient_by_mrn("MRN-4471")
    arif = await _get_patient_by_mrn("MRN-2205")
    ortho_slots = await _get_available_slots(client, "ORTHO")
    contested_slot_id = UUID(ortho_slots[0]["id"])
    second_slot_id = UUID(ortho_slots[1]["id"])

    call1 = await _create_verified_confirmed_call(
        client, patient_id=rohan.id, slot_id=contested_slot_id, patient_name="Rohan S.", department="Orthopedics", doctor="Dr. K. Verma"
    )
    # Create call2 verified for Arif and confirmed on same contested slot
    c2_resp = await client.post("/api/v1/calls", json={"caller_phone": "+919811000884", "language": "en"})
    call2 = UUID(c2_resp.json()["id"])
    await client.post(
        "/api/v1/patients/verify",
        json={"phone": "+919811000884", "dob": "1985-11-03", "call_id": str(call2)},
    )
    await client.post(
        f"/api/v1/calls/{call2}/confirm",
        json={
            "patient_name": "Arif K.",
            "department": "Orthopedics",
            "doctor": "Dr. K. Verma",
            "slot_id": str(contested_slot_id),
            "slot_time_display": "Tomorrow 09:00 AM",
            "caller_confirmed": True,
        },
    )

    r1, r2 = await asyncio.gather(
        client.post(
            "/api/v1/slots/book",
            json={"call_id": str(call1), "patient_id": str(rohan.id), "slot_id": str(contested_slot_id), "reason": "Knee"},
        ),
        client.post(
            "/api/v1/slots/book",
            json={"call_id": str(call2), "patient_id": str(arif.id), "slot_id": str(contested_slot_id), "reason": "Shoulder"},
        ),
    )
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [201, 409]
    winning_resp = r1 if r1.status_code == 201 else r2
    winner_appt_id = UUID(winning_resp.json()["id"])
    winner_patient_id = UUID(winning_resp.json()["patient_id"])
    winner_call_id = call1 if winner_patient_id == rohan.id else call2

    # Atomic reschedule: record confirmation for second_slot_id and move appointment
    await client.post(
        f"/api/v1/calls/{winner_call_id}/confirm",
        json={
            "patient_name": "Patient",
            "department": "Orthopedics",
            "doctor": "Dr. K. Verma",
            "slot_id": str(second_slot_id),
            "slot_time_display": "Tomorrow 10:00 AM",
            "caller_confirmed": True,
        },
    )
    resched = await client.post(
        "/api/v1/slots/reschedule",
        json={
            "call_id": str(winner_call_id),
            "patient_id": str(winner_patient_id),
            "appointment_id": str(winner_appt_id),
            "new_slot_id": str(second_slot_id),
            "prep_sent": True,
        },
    )
    assert resched.status_code == 200
    new_appt_id = UUID(resched.json()["id"])
    assert resched.json()["rescheduled_from_id"] == str(winner_appt_id)

    async with AsyncSessionFactory() as db:
        old_slot = (await db.execute(select(Slot).where(Slot.id == contested_slot_id))).scalar_one()
        new_slot = (await db.execute(select(Slot).where(Slot.id == second_slot_id))).scalar_one()
        old_appt = (await db.execute(select(Appointment).where(Appointment.id == winner_appt_id))).scalar_one()
        assert old_slot.status == "available"
        assert new_slot.status == "booked"
        assert old_appt.status == "rescheduled"

    # Clean up test appointments & restore slot in a fresh session
    async with AsyncSessionFactory() as cleanup_db:
        async with cleanup_db.begin():
            await cleanup_db.execute(text("DELETE FROM appointments WHERE id IN (:a1, :a2)"), {"a1": new_appt_id, "a2": winner_appt_id})
            await cleanup_db.execute(text("UPDATE slots SET status = 'available' WHERE id IN (:s1, :s2)"), {"s1": contested_slot_id, "s2": second_slot_id})


@pytest.mark.asyncio
async def test_escalation_blocks_booking_and_reschedule_under_concurrency(client: AsyncClient, clean_calls):
    lakshmi = await _get_patient_by_mrn("MRN-3108")
    rohan = await _get_patient_by_mrn("MRN-4471")
    ortho_slots = await _get_available_slots(client, "ORTHO")
    rad_slots = await _get_available_slots(client, "RAD")
    ortho_slot_id = UUID(ortho_slots[0]["id"])
    rad_slot_id = UUID(rad_slots[0]["id"])

    async with AsyncSessionFactory() as db:
        lakshmi_appt = (
            await db.execute(
                select(Appointment).where(Appointment.patient_id == lakshmi.id, Appointment.status == "confirmed")
            )
        ).scalar_one()

    # Setup verified & confirmed call for Rohan
    call_rohan = await _create_verified_confirmed_call(
        client, patient_id=rohan.id, slot_id=ortho_slot_id, patient_name="Rohan S.", department="Cardiology", doctor="Dr. S. Rao"
    )
    # Setup verified & confirmed call for Lakshmi
    c_lak = (await client.post("/api/v1/calls", json={"caller_phone": "+919849000619", "language": "te"})).json()["id"]
    await client.post(
        "/api/v1/patients/verify",
        json={"phone": "+919849000619", "dob": "1978-06-14", "call_id": c_lak},
    )
    await client.post(
        f"/api/v1/calls/{c_lak}/confirm",
        json={
            "patient_name": "Lakshmi R.",
            "department": "Radiology",
            "doctor": "Dr. A. Menon",
            "slot_id": str(rad_slot_id),
            "slot_time_display": "Tomorrow 10:00 AM",
            "caller_confirmed": True,
        },
    )

    # Race escalation with booking on call_rohan while holding the calls FOR UPDATE lock in another session
    # Prove that once escalation begins (holds calls row lock and commits), concurrent booking fails cleanly
    async with AsyncSessionFactory() as lock_db:
        await lock_db.begin()
        locked_call = (
            await lock_db.execute(select(Call).where(Call.id == call_rohan).with_for_update())
        ).scalar_one()
        locked_call.is_escalated = True
        locked_call.current_state = "ESCALATE"

        book_task = asyncio.create_task(
            client.post(
                "/api/v1/slots/book",
                json={"call_id": str(call_rohan), "patient_id": str(rohan.id), "slot_id": str(ortho_slot_id)},
            )
        )
        await asyncio.sleep(0.15)
        await lock_db.commit()
        book_res = await book_task
        assert book_res.status_code == 409

    # Race escalation with reschedule while holding calls FOR UPDATE lock in another session
    c_lak_race = (await client.post("/api/v1/calls", json={"caller_phone": "+919849000619", "language": "te"})).json()["id"]
    await client.post(
        "/api/v1/patients/verify",
        json={"phone": "+919849000619", "dob": "1978-06-14", "call_id": c_lak_race},
    )
    await client.post(
        f"/api/v1/calls/{c_lak_race}/confirm",
        json={
            "patient_name": "Lakshmi R.",
            "department": "Radiology",
            "doctor": "Dr. A. Menon",
            "slot_id": str(rad_slot_id),
            "slot_time_display": "Tomorrow 10:00 AM",
            "caller_confirmed": True,
        },
    )
    async with AsyncSessionFactory() as lock_db2:
        await lock_db2.begin()
        locked_lak = (
            await lock_db2.execute(select(Call).where(Call.id == UUID(c_lak_race)).with_for_update())
        ).scalar_one()
        locked_lak.is_escalated = True
        locked_lak.current_state = "ESCALATE"

        resched_race_task = asyncio.create_task(
            client.post(
                "/api/v1/slots/reschedule",
                json={
                    "call_id": c_lak_race,
                    "patient_id": str(lakshmi.id),
                    "appointment_id": str(lakshmi_appt.id),
                    "new_slot_id": str(rad_slot_id),
                },
            )
        )
        await asyncio.sleep(0.15)
        await lock_db2.commit()
        resched_race_res = await resched_race_task
        assert resched_race_res.status_code == 409

    # Also test full POST /api/v1/escalate blocking reschedule on Lakshmi's call
    esc_resp = await client.post(
        "/api/v1/escalate",
        json={
            "call_id": c_lak,
            "patient_id": str(lakshmi.id),
            "rule_id": "R-01",
            "matched_symptoms": "Chest pressure, sweating",
            "llm_risk_label": "HIGH",
            "llm_risk_score": 0.94,
            "handoff_summary": "Urgent chest pressure reported during reschedule call.",
        },
    )
    assert esc_resp.status_code == 201
    esc_id = esc_resp.json()["id"]
    assert esc_resp.json()["assigned_nurse_name"] == "Triage Nurse Priya"
    assert esc_resp.json()["assigned_nurse_ext"] == "204"

    from app.core.config import get_settings

    svc_headers = {"X-Saarthi-Service-Key": get_settings().effective_service_key}
    # Active escalation list + takeover
    active = await client.get("/api/v1/escalate/active", headers=svc_headers)
    assert active.status_code == 200
    assert any(item["id"] == esc_id for item in active.json())

    resched_blocked = await client.post(
        "/api/v1/slots/reschedule",
        json={
            "call_id": c_lak,
            "patient_id": str(lakshmi.id),
            "appointment_id": str(lakshmi_appt.id),
            "new_slot_id": str(rad_slot_id),
        },
    )
    assert resched_blocked.status_code == 409

    takeover = await client.post(f"/api/v1/escalate/{esc_id}/takeover", headers=svc_headers)
    assert takeover.status_code == 200
    assert takeover.json()["status"] == "nurse_joined"

    # HUMAN_TAKEOVER state must also block booking/rescheduling
    resched_takeover_blocked = await client.post(
        "/api/v1/slots/reschedule",
        json={
            "call_id": c_lak,
            "patient_id": str(lakshmi.id),
            "appointment_id": str(lakshmi_appt.id),
            "new_slot_id": str(rad_slot_id),
        },
    )
    assert resched_takeover_blocked.status_code == 409

    # Verify SKIPPED · safety tool_calls audit logged and slots untouched
    async with AsyncSessionFactory() as db:
        skipped = (
            await db.execute(
                select(ToolCall).where(ToolCall.call_id == call_rohan, ToolCall.skipped_reason == "safety")
            )
        ).scalars().all()
        assert len(skipped) >= 1
        assert skipped[0].status_label == "SKIPPED · safety"
        slot_after = (await db.execute(select(Slot).where(Slot.id == ortho_slot_id))).scalar_one()
        assert slot_after.status == "available"


@pytest.mark.asyncio
async def test_separate_admin_slots_auth_enforcement(client: AsyncClient):
    rohan = await _get_patient_by_mrn("MRN-4471")
    ortho_slots = await _get_available_slots(client, "ORTHO")
    slot_id = UUID(ortho_slots[0]["id"])

    # Unauthenticated -> 401
    unauth = await client.post(
        "/api/v1/admin/slots/book",
        json={"patient_id": str(rohan.id), "slot_id": str(slot_id), "reason": "Desk booking"},
    )
    assert unauth.status_code == 401

    # Non-supervisor role -> 403
    nurse_cookie = create_session_token("nurse_priya", role="triage_nurse")
    client.cookies.set("saarthi_session", nurse_cookie)
    forbidden = await client.post(
        "/api/v1/admin/slots/book",
        json={"patient_id": str(rohan.id), "slot_id": str(slot_id), "reason": "Desk booking"},
    )
    assert forbidden.status_code == 403
    client.cookies.clear()

    # Supervisor login succeeds
    login = await client.post(
        "/api/v1/auth/login",
        json={"username": "supervisor", "password": "change-me-local-dev-only"},
    )
    assert login.status_code == 200
    admin_book = await client.post(
        "/api/v1/admin/slots/book",
        json={"patient_id": str(rohan.id), "slot_id": str(slot_id), "reason": "Desk booking"},
    )
    assert admin_book.status_code == 201
    appt_id = UUID(admin_book.json()["id"])

    async with AsyncSessionFactory() as db:
        async with db.begin():
            await db.execute(text("DELETE FROM appointments WHERE id = :aid"), {"aid": appt_id})
            await db.execute(text("UPDATE slots SET status = 'available' WHERE id = :sid"), {"sid": slot_id})


@pytest.mark.asyncio
async def test_notify_simulated_and_latency_metrics_and_validation_masking(
    client: AsyncClient, clean_calls, isolated_offline_providers
):
    from app.core.config import get_settings

    svc_headers = {"X-Saarthi-Service-Key": get_settings().effective_service_key}
    # Empty metrics returns nulls
    empty_metrics = await client.get("/api/v1/calls/metrics", headers=svc_headers)
    assert empty_metrics.status_code == 200
    assert empty_metrics.json()["calls_today"] is None
    assert empty_metrics.json()["p50_response_latency_ms"] is None

    # Simulated WhatsApp notification
    notif = await client.post(
        "/api/v1/notify/whatsapp",
        headers=svc_headers,
        json={
            "recipient_phone": "+919800000412",
            "template_type": "booking_confirmation",
            "message_body": "Confirmed appointment for +919800000412 MRN-4471",
        },
    )
    assert notif.status_code == 201
    n_data = notif.json()
    assert n_data["delivery_status"] == "simulated"
    assert n_data["recipient_masked"] == "+91 98•• ••• 412"
    assert "9800000412" not in n_data["message_body"]
    assert "MRN-4471" not in n_data["message_body"]

    logs = await client.get("/api/v1/notify/logs", headers=svc_headers)
    assert logs.status_code == 200
    assert len(logs.json()) >= 1

    # Validation 422 strips raw input
    bad_turn = await client.post(
        "/api/v1/calls",
        json={"caller_phone": "x" * 100},
    )
    assert bad_turn.status_code == 422
    assert "input" not in str(bad_turn.json())

    # Transcript PII masking + latency percentiles (1000ms, 1100ms, 1500ms -> p50=1100ms)
    call_id = (await client.post("/api/v1/calls", json={"caller_phone": "+919800000412"})).json()["id"]
    await client.post(
        f"/api/v1/calls/{call_id}/turns",
        json={"speaker": "caller", "text": "My number is +919800000412 and MRN-4471", "offset_sec": 4},
    )
    for idx, lat in enumerate([1000.0, 1100.0, 1500.0]):
        await client.post(
            f"/api/v1/calls/{call_id}/turns",
            json={"speaker": "saarthi", "text": f"Response {idx}", "offset_sec": 6 + idx, "latency_ms": lat},
        )

    detail = await client.get(f"/api/v1/calls/{call_id}", headers=svc_headers)
    assert detail.status_code == 200
    d_body = detail.json()
    assert "9800000412" not in d_body["transcripts"][0]["text"]
    assert "MRN-4471" not in d_body["transcripts"][0]["text"]
    assert d_body["p50_latency_ms"] == pytest.approx(1100.0)

    metrics = await client.get("/api/v1/calls/metrics", headers=svc_headers)
    assert metrics.status_code == 200
    m = metrics.json()
    assert m["calls_today"] == 1
    assert m["p50_response_latency_ms"] == pytest.approx(1100.0)
    assert m["sample_count"] == 3
