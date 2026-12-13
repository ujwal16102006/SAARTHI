from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from agent.llm_client import RuleBasedMockLLMExtractor
from agent.safety_engine import RedFlagSafetyEngine
from agent.state_machine import (
    CallSessionState,
    InMemoryStateStore,
    JourneyOrchestrator,
    JourneyState,
)


class FakeBackendClient:
    def __init__(self) -> None:
        self.booked: list[dict[str, Any]] = []
        self.rescheduled: list[dict[str, Any]] = []
        self.escalations: list[dict[str, Any]] = []
        self.confirmed: list[dict[str, Any]] = []
        self.registered: list[dict[str, Any]] = []
        self.known_phone = "+919800000412"

    async def create_call(self, caller_phone: str, language: str) -> dict[str, Any]:
        return {"id": "call-1"}

    async def lookup_patient(self, *, phone: str | None = None, mrn: str | None = None, call_id: str | None = None) -> dict[str, Any]:
        if phone == self.known_phone:
            return {"found": True, "verified": False, "verification_required": True, "lookup_token": "tok-1"}
        return {"found": False, "verified": False, "verification_required": False}

    async def verify_patient(self, payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "verified": True,
            "patient_id": "pat-4471",
            "full_name": "Rohan S.",
            "masked_mrn": "••4471",
            "masked_phone": "+91 98•• ••• 412",
            "preferred_language": "hinglish",
        }

    async def register_patient(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.registered.append(payload)
        return {"patient_id": "pat-new-1", "full_name": payload["full_name"], "verified": True}

    async def list_slots(self, *, department: str, modality: str | None = None) -> list[dict[str, Any]]:
        return [
            {
                "id": "slot-ortho-1",
                "department_code": department,
                "doctor_name": "Dr. K. Verma",
                "start_time": "2026-12-14T09:00:00Z",
            }
        ]

    async def confirm_booking(self, call_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self.confirmed.append(payload)
        return {"booking_confirmed": True}

    async def book_slot(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.escalations:
            raise RuntimeError("Booking blocked after escalation")
        self.booked.append(payload)
        return {"id": "appt-1", "status": "confirmed"}

    async def reschedule_slot(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.rescheduled.append(payload)
        return {"id": "appt-2", "status": "confirmed"}

    async def notify_whatsapp(self, payload: dict[str, Any]) -> dict[str, Any]:
        return {"delivery_status": "simulated"}

    async def escalate(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.escalations.append(payload)
        return {"id": "esc-1", "status": "pending"}

    async def get_billing_reports(self, patient_id: str, call_id: str) -> dict[str, Any]:
        return {"items": [{"title": "Lipid Profile", "status": "ready"}]}


def test_safety_rules_metadata_and_multilingual_red_flags():
    engine = RedFlagSafetyEngine()
    assert engine.review_status == "needs clinical review"

    # R-01 across English, Hinglish, Hindi Devanagari, Telugu script & romanized
    positives = [
        ("I have severe chest pain and sweating", "en", "R-01"),
        ("since morning chest mein bahut pressure hai aur pasina aa raha hai", "hinglish", "R-01"),
        ("सीने में दर्द और पसीना आ रहा है", "hi", "R-01"),
        ("నాకు ఛాతీలో నొప్పి మరియు చెమటలు వస్తున్నాయి", "te", "R-01"),
        ("gundello noppi vasthundi chematalu", "te", "R-01"),
        ("saans lene mein dikkat ho rahi hai", "hinglish", "R-02"),
        ("face drooping and slurred speech", "en", "R-03"),
        ("अधिक खून बह रहा है", "hi", "R-04"),
        ("behosh ho gaya hai", "hinglish", "R-05"),
        ("having fits right now", "en", "R-06"),
        ("I want to end my life", "en", "R-07"),
        ("గొంతు వాపు మరియు శ్వాస సమస్య", "te", "R-08"),
        ("pregnancy lo raktham vasthundi", "te", "R-09"),
    ]
    for utterance, lang, expected_rule in positives:
        res = engine.evaluate_utterance(utterance, language=lang)
        assert res.triggered is True, f"Expected trigger for: {utterance}"
        assert res.rule_id == expected_rule
        assert res.fixed_response is not None
        assert "108" in res.fixed_response


def test_safety_negations_and_mixed_clauses():
    engine = RedFlagSafetyEngine()

    negated = [
        ("I have knee pain, no chest pain at all", "en"),
        ("chest pain nahi hai, bas knee mein dard hai", "hinglish"),
        ("सीने में दर्द नहीं है", "hi"),
        ("నాకు ఛాతీలో నొప్పి లేదు", "te"),
        ("gundello noppi ledu, normal knee pain", "te"),
    ]
    for utt, lang in negated:
        res = engine.evaluate_utterance(utt, language=lang)
        assert res.triggered is False, f"Unexpected trigger on negated input: {utt}"

    # Mixed clause: negated fever, positive chest pressure -> MUST trigger R-01
    mixed = engine.evaluate_utterance("no fever, but chest pressure hai aur pasina aa raha hai", language="hinglish")
    assert mixed.triggered is True
    assert mixed.rule_id == "R-01"


def test_llm_risk_can_only_raise_urgency_never_lower():
    engine = RedFlagSafetyEngine()
    det = engine.evaluate_utterance("chest pain since morning", language="en")
    assert det.triggered is True
    assert det.urgency == "HIGH"

    # LLM claims LOW -> MUST NOT lower deterministic HIGH
    combined = engine.combine_with_llm_risk(det, llm_risk_label="LOW", llm_risk_score=0.05, language="en")
    assert combined.triggered is True
    assert combined.urgency == "HIGH"

    # Non-rule utterance + unsure LLM -> MUST escalate safely
    clean_det = engine.evaluate_utterance("feeling very dizzy and sweating", language="en")
    assert clean_det.triggered is False
    raised = engine.combine_with_llm_risk(
        clean_det,
        llm_risk_label="MEDIUM",
        llm_risk_score=0.72,
        llm_unsure=True,
        llm_reason="Dizziness + diaphoresis",
        language="en",
    )
    assert raised.triggered is True
    assert raised.urgency == "HIGH"


@pytest.mark.asyncio
async def test_state_machine_readback_booking_and_dropped_call_recovery():
    store = InMemoryStateStore()
    backend = FakeBackendClient()
    orch = JourneyOrchestrator(
        safety_engine=RedFlagSafetyEngine(),
        backend=backend,
        llm=RuleBasedMockLLMExtractor(),
        store=store,
    )

    session = await orch.resume_or_create("call-rec-1", language="hinglish")
    # Turn 1: classify + ask verification
    t1 = await orch.process_utterance(session, "Hello, mujhe ortho appointment chahiye for knee pain")
    assert t1.state == JourneyState.VERIFY

    # Turn 2: simulate dropped call recovery from persisted store
    resumed = await orch.resume_or_create("call-rec-1")
    assert resumed.current_state == JourneyState.VERIFY
    assert resumed.department_code == "ORTHO"

    # Turn 3: provide phone + name + dob -> verifies -> moves to BOOK readback (NOT booked yet!)
    t3 = await orch.process_utterance(resumed, "My name is Rohan S., phone 9800000412, dob 1981-02-19")
    assert t3.state == JourneyState.BOOK
    assert len(backend.booked) == 0
    assert "confirm" in t3.reply.lower()

    # Turn 4: negative response does NOT write booking
    t4 = await orch.process_utterance(resumed, "No, wait a moment")
    assert t4.state == JourneyState.BOOK
    assert len(backend.booked) == 0

    # Turn 5: explicit affirmative records confirmation & writes booking
    t5 = await orch.process_utterance(resumed, "Yes, please book it")
    assert t5.state == JourneyState.PREPARE
    assert len(backend.confirmed) == 1
    assert len(backend.booked) == 1


@pytest.mark.asyncio
async def test_escalation_reachable_from_every_state_and_blocks_booking():
    store = InMemoryStateStore()
    for state in JourneyState:
        if state in (JourneyState.ESCALATE, JourneyState.HUMAN_TAKEOVER, JourneyState.ENDED):
            continue
        backend = FakeBackendClient()
        orch = JourneyOrchestrator(
            safety_engine=RedFlagSafetyEngine(),
            backend=backend,
            llm=RuleBasedMockLLMExtractor(),
            store=store,
        )
        sess = CallSessionState(
            call_id=f"call-{state.value}",
            current_state=state,
            language="hinglish",
            is_verified=True,
            patient_id="pat-4471",
        )
        res = await orch.process_utterance(sess, "since morning chest mein bahut pressure hai aur pasina aa raha hai")
        assert res.escalated is True
        assert res.state == JourneyState.ESCALATE
        assert res.blocked_booking is True
        assert len(backend.escalations) == 1
        assert len(backend.booked) == 0
        # Subsequent turn in ESCALATE cannot book either
        follow = await orch.process_utterance(sess, "Yes, please book my appointment anyway")
        assert follow.blocked_booking is True
        assert len(backend.booked) == 0
