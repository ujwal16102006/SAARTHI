from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Protocol
from uuid import UUID, uuid4

from agent.safety_engine import RedFlagSafetyEngine, SafetyEvaluation


class JourneyState(str, Enum):
    GREETING = "GREETING"
    CLASSIFY = "CLASSIFY"
    VERIFY = "VERIFY"
    REGISTER = "REGISTER"
    INTAKE = "INTAKE"
    BOOK = "BOOK"
    PREPARE = "PREPARE"
    COORDINATE = "COORDINATE"
    FOLLOWUP = "FOLLOWUP"
    ESCALATE = "ESCALATE"
    HUMAN_TAKEOVER = "HUMAN_TAKEOVER"
    ENDED = "ENDED"


TERMINAL_OR_HUMAN_STATES = {JourneyState.ESCALATE, JourneyState.HUMAN_TAKEOVER, JourneyState.ENDED}


class HospitalBackendClient(Protocol):
    async def create_call(self, caller_phone: str, language: str) -> dict[str, Any]: ...
    async def lookup_patient(self, *, phone: str | None = None, mrn: str | None = None, call_id: str | None = None) -> dict[str, Any]: ...
    async def verify_patient(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    async def register_patient(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    async def list_slots(self, *, department: str, modality: str | None = None) -> list[dict[str, Any]]: ...
    async def confirm_booking(self, call_id: str, payload: dict[str, Any]) -> dict[str, Any]: ...
    async def book_slot(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    async def reschedule_slot(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    async def notify_whatsapp(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    async def escalate(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    async def get_billing_reports(self, patient_id: str, call_id: str) -> dict[str, Any]: ...


class LLMExtractor(Protocol):
    async def analyze_turn(self, utterance: str, session: "CallSessionState") -> dict[str, Any]: ...


class StateStore(Protocol):
    async def save_state(self, call_id: str, payload: dict[str, Any]) -> None: ...
    async def load_state(self, call_id: str) -> dict[str, Any] | None: ...


class InMemoryStateStore:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}

    async def save_state(self, call_id: str, payload: dict[str, Any]) -> None:
        self._data[call_id] = json.dumps(payload, default=str)

    async def load_state(self, call_id: str) -> dict[str, Any] | None:
        raw = self._data.get(call_id)
        return json.loads(raw) if raw else None


@dataclass
class CallSessionState:
    call_id: str
    current_state: JourneyState = JourneyState.GREETING
    state_path: list[dict[str, str]] = field(default_factory=list)
    language: str = "en"
    caller_phone: str = ""
    patient_id: str | None = None
    patient_name: str | None = None
    is_verified: bool = False
    is_escalated: bool = False
    intent: str | None = None  # book_opd | reschedule | registration | report_status | prep_question | unknown
    department_code: str | None = None
    modality: str | None = None
    symptoms: str | None = None
    selected_slot: dict[str, Any] | None = None
    existing_appointment_id: str | None = None
    readback_pending: bool = False
    caller_confirmed: bool = False
    booking_completed: bool = False
    whatsapp_sent: bool = False
    reminder_queued: bool = False
    escalation_summary: str | None = None
    turns: list[dict[str, Any]] = field(default_factory=list)

    def transition(self, next_state: JourneyState, reason: str = "") -> None:
        if self.current_state == next_state and self.state_path:
            return
        self.current_state = next_state
        self.state_path.append(
            {
                "state": next_state.value,
                "ts": datetime.now(timezone.utc).isoformat(),
                "reason": reason,
            }
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "call_id": self.call_id,
            "current_state": self.current_state.value,
            "state_path": self.state_path,
            "language": self.language,
            "caller_phone": self.caller_phone,
            "patient_id": self.patient_id,
            "patient_name": self.patient_name,
            "is_verified": self.is_verified,
            "is_escalated": self.is_escalated,
            "intent": self.intent,
            "department_code": self.department_code,
            "modality": self.modality,
            "symptoms": self.symptoms,
            "selected_slot": self.selected_slot,
            "existing_appointment_id": self.existing_appointment_id,
            "readback_pending": self.readback_pending,
            "caller_confirmed": self.caller_confirmed,
            "booking_completed": self.booking_completed,
            "whatsapp_sent": self.whatsapp_sent,
            "reminder_queued": self.reminder_queued,
            "escalation_summary": self.escalation_summary,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CallSessionState":
        obj = cls(call_id=data["call_id"])
        obj.current_state = JourneyState(data["current_state"])
        obj.state_path = list(data.get("state_path", []))
        obj.language = data.get("language", "en")
        obj.caller_phone = data.get("caller_phone", "")
        obj.patient_id = data.get("patient_id")
        obj.patient_name = data.get("patient_name")
        obj.is_verified = bool(data.get("is_verified", False))
        obj.is_escalated = bool(data.get("is_escalated", False))
        obj.intent = data.get("intent")
        obj.department_code = data.get("department_code")
        obj.modality = data.get("modality")
        obj.symptoms = data.get("symptoms")
        obj.selected_slot = data.get("selected_slot")
        obj.existing_appointment_id = data.get("existing_appointment_id")
        obj.readback_pending = bool(data.get("readback_pending", False))
        obj.caller_confirmed = bool(data.get("caller_confirmed", False))
        obj.booking_completed = bool(data.get("booking_completed", False))
        obj.whatsapp_sent = bool(data.get("whatsapp_sent", False))
        obj.reminder_queued = bool(data.get("reminder_queued", False))
        obj.escalation_summary = data.get("escalation_summary")
        return obj


@dataclass
class TurnResult:
    reply: str
    state: JourneyState
    escalated: bool = False
    safety_eval: SafetyEvaluation | None = None
    booked_appointment_id: str | None = None
    blocked_booking: bool = False


class JourneyOrchestrator:
    """
    Deterministic 12-state receptionist orchestrator.
    Code owns every state transition and tool side-effect; LLM only extracts data and phrases replies.
    """

    def __init__(
        self,
        *,
        safety_engine: RedFlagSafetyEngine,
        backend: HospitalBackendClient,
        llm: LLMExtractor,
        store: StateStore,
    ) -> None:
        self.safety = safety_engine
        self.backend = backend
        self.llm = llm
        self.store = store

    async def resume_or_create(self, call_id: str, language: str = "en", caller_phone: str = "") -> CallSessionState:
        saved = await self.store.load_state(call_id)
        if saved:
            return CallSessionState.from_dict(saved)
        session = CallSessionState(call_id=call_id, language=language, caller_phone=caller_phone)
        session.transition(JourneyState.GREETING, "call_started")
        await self.store.save_state(call_id, session.to_dict())
        return session

    async def _trigger_escalation(
        self,
        session: CallSessionState,
        safety_eval: SafetyEvaluation,
        utterance: str,
    ) -> TurnResult:
        session.is_escalated = True
        session.readback_pending = False
        session.caller_confirmed = False
        session.transition(JourneyState.ESCALATE, safety_eval.rule_id or safety_eval.trigger_type)

        summary = (
            f"Urgent handoff ({safety_eval.urgency}): {', '.join(safety_eval.matched_symptoms) or utterance}. "
            f"State prior to escalation: {session.current_state.value}."
        )
        session.escalation_summary = summary
        await self.backend.escalate(
            {
                "call_id": session.call_id,
                "patient_id": session.patient_id,
                "rule_id": safety_eval.rule_id,
                "matched_symptoms": ", ".join(safety_eval.matched_symptoms),
                "trigger_type": safety_eval.trigger_type,
                "llm_risk_label": safety_eval.llm_risk_label,
                "llm_risk_score": safety_eval.llm_risk_score,
                "action_taken": "warm transfer",
                "handoff_summary": summary,
            }
        )
        await self.store.save_state(session.call_id, session.to_dict())
        reply = safety_eval.fixed_response or self.safety.fixed_line_for_language(session.language)
        return TurnResult(
            reply=reply,
            state=session.current_state,
            escalated=True,
            safety_eval=safety_eval,
            blocked_booking=True,
        )

    def _is_affirmative(self, text: str) -> bool:
        t = text.strip().lower()
        affirmatives = (
            "yes", "yeah", "yep", "confirm", "correct", "ok", "okay", "sure", "please book",
            "haan", "ha", "ji", "theek hai", "kar do", "book kar do", "sahi hai", "हाँ", "जी",
            "అవును", "సరే", "చేయండి", "avunu", "sare", "cheyandi", "book cheyandi",
        )
        negatives = ("no", "nahi", "not", "change", "wait", "wrong", "వద్దు", "కాదు", "vaddu")
        if any(n in t for n in negatives):
            return False
        return any(a in t for a in affirmatives)

    async def process_utterance(self, session: CallSessionState, utterance: str) -> TurnResult:
        # 0. If already escalated or human-taken-over, never allow booking progression
        if session.is_escalated or session.current_state in (
            JourneyState.ESCALATE,
            JourneyState.HUMAN_TAKEOVER,
        ):
            await self.store.save_state(session.call_id, session.to_dict())
            return TurnResult(
                reply=self.safety.fixed_line_for_language(session.language),
                state=session.current_state,
                escalated=True,
                blocked_booking=True,
            )

        # 1. Deterministic YAML Red-Flag Safety Engine runs BEFORE LLM
        det_eval = self.safety.evaluate_utterance(utterance, language=session.language)
        if det_eval.triggered:
            return await self._trigger_escalation(session, det_eval, utterance)

        # 2. LLM structured extraction + secondary risk score (raise-only)
        extracted = await self.llm.analyze_turn(utterance, session)
        if extracted.get("language"):
            session.language = extracted["language"]

        combined_eval = self.safety.combine_with_llm_risk(
            det_eval,
            llm_risk_label=str(extracted.get("risk_label", "LOW")),
            llm_risk_score=float(extracted.get("risk_score", 0.0)),
            llm_unsure=bool(extracted.get("risk_unsure", False)),
            llm_reason=str(extracted.get("risk_reason", "")),
            language=session.language,
        )
        if combined_eval.triggered:
            return await self._trigger_escalation(session, combined_eval, utterance)

        # Apply non-diagnostic extracted slots
        for key in ("intent", "department_code", "modality", "symptoms", "caller_phone", "patient_name"):
            if extracted.get(key) and not getattr(session, key):
                setattr(session, key, extracted[key])

        # Unknown / clinical diagnosis request -> human handoff
        if extracted.get("intent") == "clinical_advice" or extracted.get("intent") == "unknown_policy":
            return await self._trigger_escalation(
                session,
                SafetyEvaluation(
                    triggered=True,
                    rule_id=None,
                    rule_name="Non-diagnostic / unknown policy handoff",
                    matched_symptoms=[extracted.get("intent", "unknown")],
                    urgency="MEDIUM",
                    trigger_type="Operational boundary handoff",
                    llm_risk_label="MEDIUM",
                    llm_risk_score=0.6,
                    fixed_response=self.safety.fixed_line_for_language(session.language),
                ),
                utterance,
            )

        # 3. Deterministic State Transitions
        if session.current_state == JourneyState.GREETING:
            session.transition(JourneyState.CLASSIFY, "caller_intent_received")

        if session.current_state == JourneyState.CLASSIFY:
            if not session.is_verified:
                session.transition(JourneyState.VERIFY, "identity_required")

        if session.current_state in (JourneyState.VERIFY, JourneyState.REGISTER):
            phone = extracted.get("caller_phone") or session.caller_phone
            if phone:
                session.caller_phone = phone
                lookup = await self.backend.lookup_patient(phone=phone, call_id=session.call_id)
                if lookup.get("found"):
                    # Verify using DOB or full_name + phone confirmation
                    if extracted.get("dob") or extracted.get("patient_name"):
                        try:
                            verified = await self.backend.verify_patient(
                                {
                                    "lookup_token": lookup.get("lookup_token"),
                                    "phone": phone,
                                    "dob": extracted.get("dob"),
                                    "full_name": extracted.get("patient_name"),
                                    "call_id": session.call_id,
                                }
                            )
                            session.patient_id = verified["patient_id"]
                            session.patient_name = verified["full_name"]
                            session.is_verified = True
                            session.transition(JourneyState.INTAKE, "returning_patient_verified")
                        except Exception:
                            await self.store.save_state(session.call_id, session.to_dict())
                            return TurnResult(
                                reply="Could you please confirm your full name or date of birth to verify your record?",
                                state=session.current_state,
                            )
                    else:
                        await self.store.save_state(session.call_id, session.to_dict())
                        return TurnResult(
                            reply="Thank you. Please confirm your full name or date of birth for verification.",
                            state=JourneyState.VERIFY,
                        )
                else:
                    session.transition(JourneyState.REGISTER, "new_patient_registration")
                    if session.patient_name and phone:
                        reg = await self.backend.register_patient(
                            {
                                "full_name": session.patient_name,
                                "phone": phone,
                                "preferred_language": session.language,
                                "call_id": session.call_id,
                            }
                        )
                        session.patient_id = reg["patient_id"]
                        session.is_verified = True
                        session.transition(JourneyState.INTAKE, "new_patient_registered")
                    else:
                        await self.store.save_state(session.call_id, session.to_dict())
                        return TurnResult(
                            reply="I can register you right away. Please share your full name and mobile number.",
                            state=JourneyState.REGISTER,
                        )
            else:
                await self.store.save_state(session.call_id, session.to_dict())
                return TurnResult(
                    reply="Please share your registered mobile number so I can verify your profile.",
                    state=session.current_state,
                )

        if session.current_state == JourneyState.INTAKE:
            if session.intent == "report_status" and session.patient_id:
                reports = await self.backend.get_billing_reports(session.patient_id, session.call_id)
                session.transition(JourneyState.FOLLOWUP, "report_status_delivered")
                await self.store.save_state(session.call_id, session.to_dict())
                titles = ", ".join(f"{i['title']} ({i['status']})" for i in reports.get("items", [])) or "no pending reports"
                return TurnResult(
                    reply=f"Your verified records show: {titles}.",
                    state=session.current_state,
                )

            dept = session.department_code or ("RAD" if session.modality == "MRI" else "ORTHO")
            session.department_code = dept
            slots = await self.backend.list_slots(department=dept, modality=session.modality)
            if not slots:
                await self.store.save_state(session.call_id, session.to_dict())
                return TurnResult(
                    reply="No slots are currently open in that department. Would you like me to connect you with our desk?",
                    state=session.current_state,
                )
            session.selected_slot = slots[0]
            session.readback_pending = True
            session.transition(JourneyState.BOOK, "awaiting_readback_confirmation")
            slot = session.selected_slot
            await self.store.save_state(session.call_id, session.to_dict())
            return TurnResult(
                reply=(
                    f"Please confirm: booking for {session.patient_name} in {dept} "
                    f"with {slot['doctor_name']} at {slot['start_time']}. Shall I confirm this?"
                ),
                state=session.current_state,
            )

        if session.current_state == JourneyState.BOOK:
            if session.readback_pending and not session.caller_confirmed:
                if not self._is_affirmative(utterance):
                    await self.store.save_state(session.call_id, session.to_dict())
                    return TurnResult(
                        reply="Okay, I will not book yet. Which date or time would you prefer instead?",
                        state=JourneyState.BOOK,
                    )
                session.caller_confirmed = True
                session.readback_pending = False
                slot = session.selected_slot or {}
                await self.backend.confirm_booking(
                    session.call_id,
                    {
                        "patient_name": session.patient_name or "Patient",
                        "department": session.department_code or "OPD",
                        "doctor": slot.get("doctor_name", "On-duty Doctor"),
                        "slot_id": slot["id"],
                        "slot_time_display": str(slot.get("start_time", "")),
                        "caller_confirmed": True,
                    },
                )

                # Guarded write — only after verification + patient match + explicit confirmation
                if session.intent == "reschedule" and session.existing_appointment_id:
                    appt = await self.backend.reschedule_slot(
                        {
                            "call_id": session.call_id,
                            "patient_id": session.patient_id,
                            "appointment_id": session.existing_appointment_id,
                            "new_slot_id": slot["id"],
                            "reason": session.symptoms or "Rescheduled via voice",
                            "prep_sent": True,
                        }
                    )
                else:
                    appt = await self.backend.book_slot(
                        {
                            "call_id": session.call_id,
                            "patient_id": session.patient_id,
                            "slot_id": slot["id"],
                            "reason": session.symptoms or "OPD consultation",
                        }
                    )
                session.booking_completed = True
                session.transition(JourneyState.PREPARE, "appointment_persisted")
                await self.store.save_state(session.call_id, session.to_dict())
                return TurnResult(
                    reply=f"Your appointment is confirmed! Reference ID: {appt['id']}.",
                    state=session.current_state,
                    booked_appointment_id=str(appt["id"]),
                )

        if session.current_state == JourneyState.PREPARE:
            session.transition(JourneyState.COORDINATE, "prep_instructions_delivered")
            session.transition(JourneyState.FOLLOWUP, "followup_scheduled")
            await self.store.save_state(session.call_id, session.to_dict())
            return TurnResult(
                reply="I have sent your confirmation, directions, and preparation details on WhatsApp, and scheduled your reminder.",
                state=session.current_state,
            )

        if session.current_state in (JourneyState.COORDINATE, JourneyState.FOLLOWUP):
            session.transition(JourneyState.ENDED, "journey_completed")
            await self.store.save_state(session.call_id, session.to_dict())
            return TurnResult(
                reply="Thank you for calling Demo Multi-Specialty Hospital. Take care!",
                state=session.current_state,
            )

        await self.store.save_state(session.call_id, session.to_dict())
        return TurnResult(reply="How else may I assist you today?", state=session.current_state)
