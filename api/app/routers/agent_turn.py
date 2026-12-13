from __future__ import annotations

import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

def _resolve_agent_root() -> str:
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "agent" / "state_machine.py").is_file():
            return str(parent)
    return str(here.parents[min(2, len(here.parents) - 1)])


_ROOT_DIR = _resolve_agent_root()
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import AsyncSessionFactory, get_db
from app.core.masking import mask_mrn, mask_phone, mask_pii_text, sanitize_tool_args
from app.core.redis_client import get_redis, publish_event, set_call_state
from app.models import Appointment, Call, Department, Doctor, Escalation, Patient, Slot, Staff, ToolCall, TranscriptTurn
from app.services.booking_service import book_slot_for_call, reschedule_slot_for_call
from app.services.latency_service import recompute_call_latency
from app.services.notify_service import send_whatsapp_notification
from app.services.rag_service import ensure_approved_documents_indexed, query_approved_documents
from app.services.reminder_service import run_due_t24_reminders

# Reuse deterministic safety engine & LLM extractor from agent/
from agent.llm_client import OpenAICompatibleLLMExtractor
from agent.safety_engine import RedFlagSafetyEngine
from agent.state_machine import CallSessionState

router = APIRouter(prefix="/api/v1/agent", tags=["agent"])

_safety_engine = RedFlagSafetyEngine()
_llm_extractor = OpenAICompatibleLLMExtractor()


class AgentTurnRequest(BaseModel):
    call_id: UUID
    utterance: str = Field(min_length=1, max_length=2000)
    language: str | None = None
    latency_mode: str = Field(default="text", pattern="^(text|audio)$")


class AgentTurnResponse(BaseModel):
    call_id: UUID
    reply: str
    current_state: str
    state_path: list[dict[str, Any]]
    escalated: bool
    agent_muted: bool = False
    booked_appointment_id: UUID | None = None
    whatsapp_status: str | None = None
    rag_grounded: bool | None = None
    latency_ms: float
    department_code: str | None = None
    department_name: str | None = None
    doctors: list[dict[str, Any]] = []
    available_slots: list[dict[str, Any]] = []
    pending_slot: dict[str, Any] | None = None
    booked_appointment: dict[str, Any] | None = None
    patient_summary: dict[str, Any] | None = None


class AgentSelectSlotRequest(BaseModel):
    call_id: UUID
    slot_id: UUID
    reschedule_appointment_id: UUID | None = None


class AgentCancelPendingRequest(BaseModel):
    call_id: UUID


def _normalize_phone_e164(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10:
        return f"+91{digits}"
    if raw.strip().startswith("+") and digits:
        return f"+{digits}"
    return f"+{digits}" if digits else raw.strip()


def _parse_optional_dob(raw: Any) -> date | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        parsed = date.fromisoformat(raw.strip())
        return parsed if parsed <= date.today() else None
    except ValueError:
        return None


def _is_affirmative(text: str) -> bool:
    t = text.strip().lower()
    negatives = ("no", "nahi", "not", "change", "wait", "wrong", "వద్దు", "కాదు", "vaddu", "नहीं")
    if any(n in t for n in negatives):
        return False
    affirmatives = (
        "yes", "yeah", "yep", "confirm", "correct", "ok", "okay", "sure", "please book",
        "haan", "ha", "ji", "theek hai", "kar do", "book kar do", "sahi hai", "हाँ", "जी",
        "అవును", "సరే", "చేయండి", "avunu", "sare", "cheyandi", "book cheyandi",
    )
    return any(a in t for a in affirmatives)


def _extract_name_enhanced(utterance: str) -> str | None:
    patterns = [
        r"(?:mera naam|my name is|name is|i am|naam)\s+([A-Za-z]+(?:\s+[A-Za-z.]+)?)",
        r"(?:నా పేరు|నేను)\s+([A-Za-z.\s]+)",
    ]
    for pat in patterns:
        m = re.search(pat, utterance, re.I)
        if m:
            cleaned = re.sub(r"\b(?:hai|hoon|aur|and)\b.*$", "", m.group(1), flags=re.I).strip()
            if cleaned:
                return cleaned
    return None


@router.post("/turn", response_model=AgentTurnResponse)
async def process_agent_turn(req: AgentTurnRequest, db: AsyncSession = Depends(get_db)):
    t0 = time.perf_counter()
    redis = get_redis()

    # Check if AI agent was muted via human takeover or nurse join
    muted_flag = await redis.get(f"saarthi:call:{req.call_id}:mute")

    call = (await db.execute(select(Call).where(Call.id == req.call_id))).scalar_one_or_none()
    if call is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call not found")

    if muted_flag == "1" or call.current_state == "HUMAN_TAKEOVER":
        turn_caller = TranscriptTurn(
            call_id=req.call_id,
            speaker="caller",
            text=mask_pii_text(req.utterance),
            language=req.language or call.language,
            offset_sec=max(0, int((datetime.now(timezone.utc) - call.started_at).total_seconds())),
        )
        db.add(turn_caller)
        await db.commit()
        await publish_event({"type": "transcript", "call_id": str(req.call_id), "speaker": "caller", "text": turn_caller.text})
        return AgentTurnResponse(
            call_id=req.call_id,
            reply="",
            current_state="HUMAN_TAKEOVER",
            state_path=call.state_path or [],
            escalated=call.is_escalated,
            agent_muted=True,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    lang = req.language or call.language or "en"
    offset_sec = max(0, int((datetime.now(timezone.utc) - call.started_at).total_seconds()))

    # Record caller turn immediately (masked)
    caller_turn = TranscriptTurn(
        call_id=req.call_id,
        speaker="caller",
        text=mask_pii_text(req.utterance),
        language=lang,
        offset_sec=offset_sec,
    )
    db.add(caller_turn)
    await db.commit()
    await publish_event(
        {"type": "transcript", "call_id": str(req.call_id), "speaker": "caller", "text": caller_turn.text, "offset_sec": offset_sec}
    )

    # Already escalated -> keep blocking booking & return fixed safety line
    if call.is_escalated or call.current_state == "ESCALATE":
        reply = _safety_engine.fixed_line_for_language(lang)
        lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        db.add(
            TranscriptTurn(
                call_id=req.call_id,
                speaker="saarthi",
                text=reply,
                language=lang,
                offset_sec=offset_sec + 1,
                latency_ms=lat_ms,
                latency_mode=req.latency_mode,
            )
        )
        await db.commit()
        return AgentTurnResponse(
            call_id=req.call_id,
            reply=reply,
            current_state=call.current_state,
            state_path=call.state_path or [],
            escalated=True,
            latency_ms=lat_ms,
        )

    # 1. Deterministic Red-Flag Safety Engine BEFORE LLM
    det_eval = _safety_engine.evaluate_utterance(req.utterance, language=lang)
    sess_stub = CallSessionState(call_id=str(call.id), language=lang)
    extracted = await _llm_extractor.analyze_turn(req.utterance, sess_stub)
    if not extracted.get("patient_name"):
        inferred_name = _extract_name_enhanced(req.utterance)
        if inferred_name:
            extracted["patient_name"] = inferred_name
    if extracted.get("language"):
        lang = extracted["language"]
        call.language = lang

    combined = _safety_engine.combine_with_llm_risk(
        det_eval,
        llm_risk_label=str(extracted.get("risk_label", "LOW")),
        llm_risk_score=float(extracted.get("risk_score", 0.0)),
        llm_unsure=bool(extracted.get("risk_unsure", False)),
        llm_reason=str(extracted.get("risk_reason", "")),
        language=lang,
    )

    if combined.triggered:
        now = datetime.now(timezone.utc)
        await db.commit()
        async with AsyncSessionFactory() as esc_db:
            async with esc_db.begin():
                locked_call = (await esc_db.execute(select(Call).where(Call.id == req.call_id).with_for_update())).scalar_one()
                nurse = (
                    await esc_db.execute(
                        select(Staff).where(Staff.role == "triage_nurse", Staff.is_available.is_(True)).limit(1)
                    )
                ).scalar_one_or_none()
                n_name = nurse.name if nurse else "Triage Nurse Priya"
                n_ext = nurse.extension if nurse else "204"
                locked_call.is_escalated = True
                locked_call.is_urgent = True
                locked_call.escalated_at = now
                locked_call.current_state = "ESCALATE"
                locked_call.status = "escalating"
                locked_call.state_path = [*(locked_call.state_path or []), {"state": "ESCALATE", "ts": now.isoformat()}]
                locked_call.extracted_data = {
                    **(locked_call.extracted_data or {}),
                    "Intent": f"{locked_call.intent or 'OPD booking'} → URGENT",
                    "Language": lang,
                    "Symptoms": ", ".join(combined.matched_symptoms),
                }
                esc_db.add(
                    ToolCall(
                        call_id=req.call_id,
                        tool_name="check_red_flags(utt)",
                        args_summary=sanitize_tool_args({"rule": combined.rule_id}),
                        status_label=f"MATCH {combined.rule_id or 'LLM'}",
                        http_status=200,
                    )
                )
                esc = Escalation(
                    call_id=req.call_id,
                    patient_id=locked_call.patient_id,
                    rule_id=combined.rule_id,
                    matched_symptoms=", ".join(combined.matched_symptoms),
                    trigger_type=combined.trigger_type,
                    llm_risk_label=combined.llm_risk_label,
                    llm_risk_score=combined.llm_risk_score,
                    action_taken="warm transfer",
                    assigned_nurse_name=n_name,
                    assigned_nurse_ext=n_ext,
                    handoff_summary=mask_pii_text(
                        f"Red flag {combined.rule_id or 'LLM'}: {', '.join(combined.matched_symptoms)}. Utterance: {req.utterance}"
                    ),
                    summary_sent_at=now,
                    status="pending",
                )
                esc_db.add(esc)
                esc_db.add(
                    ToolCall(
                        call_id=req.call_id,
                        tool_name=f"escalate(triage, {combined.llm_risk_label})",
                        args_summary="warm transfer",
                        status_label="200 · 120ms",
                        http_status=200,
                        duration_ms=120,
                    )
                )
                esc_db.add(
                    ToolCall(
                        call_id=req.call_id,
                        tool_name="book_appointment()",
                        args_summary="",
                        status_label="SKIPPED · safety",
                        skipped_reason="safety",
                    )
                )

        reply = combined.fixed_response or _safety_engine.fixed_line_for_language(lang)
        lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        db.add(
            TranscriptTurn(
                call_id=req.call_id,
                speaker="saarthi",
                text=reply,
                language=lang,
                offset_sec=offset_sec + 2,
                latency_ms=lat_ms,
                latency_mode=req.latency_mode,
            )
        )
        await recompute_call_latency(db, req.call_id)
        await db.commit()
        await set_call_state(
            req.call_id,
            {"call_id": str(req.call_id), "current_state": "ESCALATE", "is_escalated": True, "is_urgent": True},
        )
        await publish_event({"type": "escalation", "call_id": str(req.call_id), "rule_id": combined.rule_id, "reply": reply})
        await db.refresh(call)
        return AgentTurnResponse(
            call_id=req.call_id,
            reply=reply,
            current_state=call.current_state,
            state_path=call.state_path or [],
            escalated=True,
            latency_ms=lat_ms,
        )

    # 2. Non-emergency deterministic journey flow
    meta = dict(call.extracted_data or {})
    if extracted.get("intent"):
        call.intent = extracted["intent"]
        meta["Intent"] = extracted["intent"]
    if extracted.get("department_code"):
        meta["Department"] = extracted["department_code"]
    if extracted.get("modality"):
        meta["Modality"] = extracted["modality"]
    if extracted.get("patient_name"):
        meta["PatientName"] = extracted["patient_name"]
    if extracted.get("caller_phone"):
        norm_phone = _normalize_phone_e164(str(extracted["caller_phone"]))
        meta["Phone"] = norm_phone
        call.caller_phone_masked = mask_phone(norm_phone)
    meta["Language"] = lang
    call.extracted_data = {**meta}

    def _advance(st: str, reason: str) -> None:
        if call.current_state != st:
            call.current_state = st
            call.state_path = [*(call.state_path or []), {"state": st, "ts": datetime.now(timezone.utc).isoformat(), "reason": reason}]

    if call.current_state == "GREETING":
        _advance("CLASSIFY", "intent_detected")

    booked_appt_id: UUID | None = None
    whatsapp_status: str | None = None
    rag_grounded: bool | None = None
    reply = ""
    ui_dept_code: str | None = meta.get("Department")
    ui_dept_name: str | None = None
    ui_doctors: list[dict[str, Any]] = []
    ui_slots: list[dict[str, Any]] = []
    ui_pending_slot: dict[str, Any] | None = None
    ui_booked_appt: dict[str, Any] | None = None
    ui_patient_summary: dict[str, Any] | None = None

    # Check if caller is asking a prep / directions question (directly via intent or post-booking keywords)
    is_prep_query = extracted.get("intent") == "prep_question" or (
        any(
            k in req.utterance.lower()
            for k in ("fast", "prep", "instruction", "eat", "water", "directions", "where", "ఫాస్టింగ్", "సూచనలు", "తినొచ్చా")
        )
        and call.current_state in ("PREPARE", "COORDINATE", "FOLLOWUP")
    )
    if is_prep_query:
        await ensure_approved_documents_indexed(db)
        dept_code = meta.get("Department")
        rag = await query_approved_documents(db, query=req.utterance, department_code=dept_code)
        rag_grounded = rag.grounded
        if rag.grounded and rag.answer:
            reply = f"From approved hospital guidelines ({rag.title}): {rag.answer}"
            _advance("PREPARE", "rag_grounded_answer")
        else:
            reply = "I do not have an approved document covering that question — connecting you to our triage staff."
            _advance("ESCALATE", "ungrounded_question_handoff")
    elif not call.is_verified:
        _advance("VERIFY", "identity_needed")
        phone = meta.get("Phone")
        if phone:
            norm_lookup = _normalize_phone_e164(str(phone))
            pat = (await db.execute(select(Patient).where(Patient.phone == norm_lookup))).scalar_one_or_none()
            if pat is not None:
                # Verify via DOB or name
                dob_str = extracted.get("dob")
                p_name = meta.get("PatientName")
                if (dob_str and pat.dob and str(pat.dob) == dob_str) or (
                    p_name and p_name.strip().lower() == pat.full_name.strip().lower()
                ):
                    call.patient_id = pat.id
                    call.is_verified = True
                    meta["Patient"] = f"Verified · MRN {mask_mrn(pat.mrn)}"
                    meta["PatientName"] = pat.full_name
                    call.extracted_data = {**meta}
                    _advance("INTAKE", "verified_returning")
                else:
                    reply = "Thank you. Please confirm your full name or date of birth to verify your identity."
            else:
                _advance("REGISTER", "new_patient")
                if meta.get("PatientName"):
                    import secrets
                    mrn = f"MRN-{1000 + secrets.randbelow(9000)}"
                    pat = Patient(
                        mrn=mrn,
                        full_name=meta["PatientName"],
                        phone=norm_lookup,
                        dob=_parse_optional_dob(extracted.get("dob")),
                        preferred_language=lang,
                    )
                    db.add(pat)
                    await db.flush()
                    call.patient_id = pat.id
                    call.is_verified = True
                    meta["Patient"] = f"Verified · MRN {mask_mrn(mrn)}"
                    call.extracted_data = {**meta}
                    _advance("INTAKE", "registered_new")
                else:
                    reply = "You are a new caller. Please share your full name to register."
        else:
            reply = "Please share your registered mobile number (or your name and mobile number to register)."

    if call.is_verified and not reply and call.current_state in ("INTAKE", "BOOK"):
        dept_code = meta.get("Department") or ("RAD" if meta.get("Modality") == "MRI" else "ORTHO")
        meta["Department"] = dept_code
        call.extracted_data = {**meta}
        dept = (await db.execute(select(Department).where(Department.code == dept_code))).scalar_one()
        ui_dept_code = dept.code
        ui_dept_name = dept.name
        ui_doctors = [
            {"id": str(d.id), "name": d.name, "specialization": d.specialization, "is_on_duty": d.is_on_duty}
            for d in dept.doctors
        ]

        modality = meta.get("Modality") or ("MRI" if dept_code == "RAD" else "OPD")
        slot_rows = (
            await db.execute(
                select(Slot, Doctor)
                .join(Doctor, Doctor.id == Slot.doctor_id)
                .where(Slot.department_id == dept.id, Slot.modality == modality, Slot.status == "available")
                .order_by(Slot.start_time.asc())
                .limit(6)
            )
        ).all()
        ui_slots = [
            {
                "slot_id": str(s.id),
                "doctor_id": str(doc.id),
                "doctor_name": doc.name,
                "department_code": dept.code,
                "department_name": dept.name,
                "modality": s.modality,
                "start_time": s.start_time.isoformat(),
                "display_time": s.start_time.strftime("%Y-%m-%d %H:%M UTC"),
            }
            for s, doc in slot_rows
        ]

        if call.current_state == "INTAKE":
            if not slot_rows:
                reply = "No open slots are available right now. Let me connect you to our desk."
            else:
                slot_obj, doc_obj = slot_rows[0]
                meta["PendingSlotId"] = str(slot_obj.id)
                meta["PendingDoctor"] = doc_obj.name
                meta["PendingTime"] = slot_obj.start_time.strftime("%Y-%m-%d %H:%M UTC")
                call.extracted_data = {**meta}
                ui_pending_slot = ui_slots[0]
                _advance("BOOK", "awaiting_readback_confirmation")
                reply = (
                    f"Please confirm your details: {meta.get('PatientName', 'Patient')}, "
                    f"{dept.name} with {doc_obj.name} at {meta['PendingTime']}. Shall I confirm?"
                )
        elif call.current_state == "BOOK":
            pending_slot_id = meta.get("PendingSlotId")
            ui_pending_slot = next((s for s in ui_slots if s["slot_id"] == pending_slot_id), None)
            if pending_slot_id and _is_affirmative(req.utterance):
                slot_uuid = UUID(pending_slot_id)
                call.booking_confirmed = True
                call.booking_confirmed_at = datetime.now(timezone.utc)
                call.booking_confirmation_payload = {
                    "patient_name": meta.get("PatientName", "Patient"),
                    "department": dept.name,
                    "doctor": meta.get("PendingDoctor", "On-duty Doctor"),
                    "slot_id": str(slot_uuid),
                    "slot_time_display": meta.get("PendingTime", ""),
                }
                await db.commit()

                # Reschedule if caller intent is reschedule & patient has an active confirmed appointment
                existing_appt = None
                if call.intent == "reschedule":
                    existing_appt = (
                        await db.execute(
                            select(Appointment)
                            .where(
                                Appointment.patient_id == call.patient_id,
                                Appointment.department_id == dept.id,
                                Appointment.status == "confirmed",
                            )
                            .order_by(Appointment.created_at.desc())
                            .limit(1)
                        )
                    ).scalar_one_or_none()

                async with AsyncSessionFactory() as tx_db:
                    if existing_appt is not None:
                        appt = await reschedule_slot_for_call(
                            tx_db,
                            call_id=req.call_id,
                            patient_id=call.patient_id,
                            appointment_id=existing_appt.id,
                            new_slot_id=slot_uuid,
                            reason="Voice reschedule",
                            prep_sent=True,
                        )
                    else:
                        appt = await book_slot_for_call(
                            tx_db,
                            call_id=req.call_id,
                            patient_id=call.patient_id,
                            slot_id=slot_uuid,
                            reason=meta.get("Intent", "OPD booking"),
                        )
                booked_appt_id = appt.id
                ui_booked_appt = {
                    "appointment_id": str(appt.id),
                    "patient_name": meta.get("PatientName", "Patient"),
                    "department": dept.name,
                    "doctor": meta.get("PendingDoctor", "On-duty Doctor"),
                    "slot_time": meta.get("PendingTime", ""),
                    "status": appt.status,
                    "rescheduled_from_id": str(appt.rescheduled_from_id) if appt.rescheduled_from_id else None,
                }
                ui_pending_slot = None

                # Phase 7 Grounded Prep + Directions + WhatsApp Confirmation + T-24h Reminder
                await ensure_approved_documents_indexed(db)
                rag = await query_approved_documents(
                    db,
                    query=f"{dept.name} {meta.get('Modality', '')} preparation directions",
                    department_code=dept.code,
                )
                rag_grounded = rag.grounded
                prep_text = rag.answer if (rag.grounded and rag.answer) else dept.floor_directions

                patient_row = (await db.execute(select(Patient).where(Patient.id == call.patient_id))).scalar_one()
                notif = await send_whatsapp_notification(
                    db,
                    patient_id=patient_row.id,
                    appointment_id=appt.id,
                    recipient_phone=patient_row.phone,
                    template_type="reschedule_confirmation" if existing_appt else "booking_confirmation",
                    message_body=f"Confirmed {dept.name} with {meta.get('PendingDoctor')} at {meta.get('PendingTime')}. {prep_text}",
                )
                whatsapp_status = notif.delivery_status

                # Queue T-24h reminder record cleanly
                await send_whatsapp_notification(
                    db,
                    patient_id=patient_row.id,
                    appointment_id=appt.id,
                    recipient_phone=patient_row.phone,
                    template_type="t24_reminder",
                    message_body=f"24h Reminder: {dept.name} appointment at {meta.get('PendingTime')}. {prep_text}",
                    scheduled_for=appt.reminder_scheduled_at or (datetime.now(timezone.utc) + timedelta(hours=1)),
                )

                call = (await db.execute(select(Call).where(Call.id == req.call_id))).scalar_one()
                _advance("PREPARE", "grounded_prep_and_whatsapp_sent")
                _advance("FOLLOWUP", "reminder_queued")
                reply = (
                    f"Confirmed! Your {dept.name} appointment with {meta.get('PendingDoctor')} at {meta.get('PendingTime')} "
                    f"is booked. {prep_text} Confirmation ({whatsapp_status}) and reminder have been queued."
                )
            else:
                reply = "No problem, I have not booked that slot yet. Would you like another time?"

    if not reply:
        reply = "How else can I assist you at Demo Multi-Specialty Hospital?"

    lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    saarthi_turn = TranscriptTurn(
        call_id=req.call_id,
        speaker="saarthi",
        text=mask_pii_text(reply),
        language=lang,
        offset_sec=offset_sec + 1,
        latency_ms=lat_ms,
        latency_mode=req.latency_mode,
    )
    db.add(saarthi_turn)
    await db.flush()
    await recompute_call_latency(db, req.call_id)
    await db.commit()
    await db.refresh(call)

    await publish_event(
        {
            "type": "turn_update",
            "call_id": str(req.call_id),
            "current_state": call.current_state,
            "reply": saarthi_turn.text,
            "latency_ms": lat_ms,
        }
    )

    if call.is_verified and call.patient_id:
        ui_patient_summary = {
            "patient_id": str(call.patient_id),
            "full_name": meta.get("PatientName", "Verified Patient"),
            "masked_mrn": meta.get("Patient", ""),
            "masked_phone": call.caller_phone_masked,
        }

    return AgentTurnResponse(
        call_id=req.call_id,
        reply=reply,
        current_state=call.current_state,
        state_path=call.state_path or [],
        escalated=call.is_escalated,
        booked_appointment_id=booked_appt_id,
        whatsapp_status=whatsapp_status,
        rag_grounded=rag_grounded,
        latency_ms=lat_ms,
        department_code=ui_dept_code,
        department_name=ui_dept_name,
        doctors=ui_doctors,
        available_slots=ui_slots,
        pending_slot=ui_pending_slot,
        booked_appointment=ui_booked_appt,
        patient_summary=ui_patient_summary,
    )


@router.post("/select-slot", response_model=AgentTurnResponse)
async def select_slot_for_call(req: AgentSelectSlotRequest, db: AsyncSession = Depends(get_db)):
    """Selects a specific slot for an active verified call and updates readback summary."""
    t0 = time.perf_counter()
    call = (await db.execute(select(Call).where(Call.id == req.call_id).with_for_update())).scalar_one_or_none()
    if call is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call not found")
    if call.is_escalated or call.current_state in ("ESCALATE", "HUMAN_TAKEOVER"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Action blocked due to active safety escalation")
    if not call.is_verified or not call.patient_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Caller identity verification required")

    slot_row = (
        await db.execute(
            select(Slot, Doctor, Department)
            .join(Doctor, Doctor.id == Slot.doctor_id)
            .join(Department, Department.id == Slot.department_id)
            .where(Slot.id == req.slot_id)
        )
    ).first()
    if slot_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Slot not found")
    slot_obj, doc_obj, dept_obj = slot_row
    if slot_obj.status != "available":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Selected slot is no longer available")

    meta = dict(call.extracted_data or {})
    display_time = slot_obj.start_time.strftime("%Y-%m-%d %H:%M UTC")
    meta["Department"] = dept_obj.code
    meta["Modality"] = slot_obj.modality
    meta["PendingSlotId"] = str(slot_obj.id)
    meta["PendingDoctor"] = doc_obj.name
    meta["PendingTime"] = display_time
    call.extracted_data = meta
    if call.current_state != "BOOK":
        call.current_state = "BOOK"
        call.state_path = [
            *(call.state_path or []),
            {"state": "BOOK", "ts": datetime.now(timezone.utc).isoformat(), "reason": "slot_selected"},
        ]

    reply = (
        f"Selected {dept_obj.name} with {doc_obj.name} at {display_time}. "
        f"Click Confirm Booking or say Yes to finalize."
    )
    lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    offset_sec = max(0, int((datetime.now(timezone.utc) - call.started_at).total_seconds()))
    db.add(
        TranscriptTurn(
            call_id=req.call_id,
            speaker="saarthi",
            text=mask_pii_text(reply),
            language=call.language,
            offset_sec=offset_sec,
            latency_ms=lat_ms,
            latency_mode="text",
        )
    )
    await db.commit()
    await db.refresh(call)
    await publish_event({"type": "turn_update", "call_id": str(req.call_id), "current_state": call.current_state})

    selected_payload = {
        "slot_id": str(slot_obj.id),
        "doctor_id": str(doc_obj.id),
        "doctor_name": doc_obj.name,
        "department_code": dept_obj.code,
        "department_name": dept_obj.name,
        "modality": slot_obj.modality,
        "start_time": slot_obj.start_time.isoformat(),
        "display_time": display_time,
    }
    return AgentTurnResponse(
        call_id=req.call_id,
        reply=reply,
        current_state=call.current_state,
        state_path=call.state_path or [],
        escalated=call.is_escalated,
        latency_ms=lat_ms,
        department_code=dept_obj.code,
        department_name=dept_obj.name,
        pending_slot=selected_payload,
    )


@router.post("/confirm-pending", response_model=AgentTurnResponse)
async def confirm_pending_booking(req: AgentSelectSlotRequest, db: AsyncSession = Depends(get_db)):
    """Atomically confirms caller intent and commits appointment (or reschedule) + RAG prep + WhatsApp."""
    t0 = time.perf_counter()
    call = (await db.execute(select(Call).where(Call.id == req.call_id).with_for_update())).scalar_one_or_none()
    if call is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call not found")
    if call.is_escalated or call.current_state in ("ESCALATE", "HUMAN_TAKEOVER"):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Action blocked due to active safety escalation")
    if not call.is_verified or not call.patient_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Caller identity verification required")

    slot_row = (
        await db.execute(
            select(Slot, Doctor, Department)
            .join(Doctor, Doctor.id == Slot.doctor_id)
            .join(Department, Department.id == Slot.department_id)
            .where(Slot.id == req.slot_id)
        )
    ).first()
    if slot_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Slot not found")
    slot_obj, doc_obj, dept_obj = slot_row

    meta = dict(call.extracted_data or {})
    display_time = slot_obj.start_time.strftime("%Y-%m-%d %H:%M UTC")
    call.booking_confirmed = True
    call.booking_confirmed_at = datetime.now(timezone.utc)
    call.booking_confirmation_payload = {
        "patient_name": meta.get("PatientName", "Patient"),
        "department": dept_obj.name,
        "doctor": doc_obj.name,
        "slot_id": str(slot_obj.id),
        "slot_time_display": display_time,
    }
    await db.commit()

    existing_appt = None
    if req.reschedule_appointment_id:
        existing_appt = (
            await db.execute(select(Appointment).where(Appointment.id == req.reschedule_appointment_id))
        ).scalar_one_or_none()
    elif call.intent == "reschedule":
        existing_appt = (
            await db.execute(
                select(Appointment)
                .where(
                    Appointment.patient_id == call.patient_id,
                    Appointment.department_id == dept_obj.id,
                    Appointment.status == "confirmed",
                )
                .order_by(Appointment.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    async with AsyncSessionFactory() as tx_db:
        if existing_appt is not None:
            appt = await reschedule_slot_for_call(
                tx_db,
                call_id=req.call_id,
                patient_id=call.patient_id,
                appointment_id=existing_appt.id,
                new_slot_id=slot_obj.id,
                reason="Confirmed reschedule",
                prep_sent=True,
            )
        else:
            appt = await book_slot_for_call(
                tx_db,
                call_id=req.call_id,
                patient_id=call.patient_id,
                slot_id=slot_obj.id,
                reason=meta.get("Intent", "OPD booking"),
            )

    await ensure_approved_documents_indexed(db)
    rag = await query_approved_documents(
        db,
        query=f"{dept_obj.name} {slot_obj.modality} preparation directions",
        department_code=dept_obj.code,
    )
    prep_text = rag.answer if (rag.grounded and rag.answer) else dept_obj.floor_directions

    patient_row = (await db.execute(select(Patient).where(Patient.id == call.patient_id))).scalar_one()
    notif = await send_whatsapp_notification(
        db,
        patient_id=patient_row.id,
        appointment_id=appt.id,
        recipient_phone=patient_row.phone,
        template_type="reschedule_confirmation" if existing_appt else "booking_confirmation",
        message_body=f"Confirmed {dept_obj.name} with {doc_obj.name} at {display_time}. {prep_text}",
    )
    await send_whatsapp_notification(
        db,
        patient_id=patient_row.id,
        appointment_id=appt.id,
        recipient_phone=patient_row.phone,
        template_type="t24_reminder",
        message_body=f"24h Reminder: {dept_obj.name} appointment at {display_time}. {prep_text}",
        scheduled_for=appt.reminder_scheduled_at or (datetime.now(timezone.utc) + timedelta(hours=1)),
    )

    call = (await db.execute(select(Call).where(Call.id == req.call_id))).scalar_one()
    now_iso = datetime.now(timezone.utc).isoformat()
    call.current_state = "FOLLOWUP"
    call.state_path = [
        *(call.state_path or []),
        {"state": "PREPARE", "ts": now_iso, "reason": "grounded_prep_and_whatsapp_sent"},
        {"state": "FOLLOWUP", "ts": now_iso, "reason": "reminder_queued"},
    ]
    reply = (
        f"Confirmed! Your {dept_obj.name} appointment with {doc_obj.name} at {display_time} is booked. "
        f"{prep_text} Confirmation ({notif.delivery_status}) queued."
    )
    lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    offset_sec = max(0, int((datetime.now(timezone.utc) - call.started_at).total_seconds()))
    db.add(
        TranscriptTurn(
            call_id=req.call_id,
            speaker="saarthi",
            text=mask_pii_text(reply),
            language=call.language,
            offset_sec=offset_sec,
            latency_ms=lat_ms,
            latency_mode="text",
        )
    )
    await recompute_call_latency(db, req.call_id)
    await db.commit()
    await db.refresh(call)
    await publish_event({"type": "turn_update", "call_id": str(req.call_id), "current_state": call.current_state})

    return AgentTurnResponse(
        call_id=req.call_id,
        reply=reply,
        current_state=call.current_state,
        state_path=call.state_path or [],
        escalated=call.is_escalated,
        booked_appointment_id=appt.id,
        whatsapp_status=notif.delivery_status,
        rag_grounded=rag.grounded,
        latency_ms=lat_ms,
        department_code=dept_obj.code,
        department_name=dept_obj.name,
        booked_appointment={
            "appointment_id": str(appt.id),
            "patient_name": meta.get("PatientName", patient_row.full_name),
            "department": dept_obj.name,
            "doctor": doc_obj.name,
            "slot_time": display_time,
            "status": appt.status,
            "rescheduled_from_id": str(appt.rescheduled_from_id) if appt.rescheduled_from_id else None,
        },
    )


@router.post("/cancel-pending", response_model=AgentTurnResponse)
async def cancel_pending_booking(req: AgentCancelPendingRequest, db: AsyncSession = Depends(get_db)):
    t0 = time.perf_counter()
    call = (await db.execute(select(Call).where(Call.id == req.call_id).with_for_update())).scalar_one_or_none()
    if call is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Call not found")

    meta = dict(call.extracted_data or {})
    meta.pop("PendingSlotId", None)
    meta.pop("PendingDoctor", None)
    meta.pop("PendingTime", None)
    call.extracted_data = meta
    call.booking_confirmed = False
    call.booking_confirmed_at = None
    call.booking_confirmation_payload = None
    if call.is_verified and call.current_state == "BOOK":
        call.current_state = "INTAKE"
        call.state_path = [
            *(call.state_path or []),
            {"state": "INTAKE", "ts": datetime.now(timezone.utc).isoformat(), "reason": "pending_slot_cancelled"},
        ]
    reply = "Selection cleared. Please select another slot or ask for another department."
    lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    await db.commit()
    await db.refresh(call)
    return AgentTurnResponse(
        call_id=req.call_id,
        reply=reply,
        current_state=call.current_state,
        state_path=call.state_path or [],
        escalated=call.is_escalated,
        latency_ms=lat_ms,
    )
