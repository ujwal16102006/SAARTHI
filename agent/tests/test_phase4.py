from __future__ import annotations

import asyncio

import pytest
from livekit.agents import voice
from livekit.plugins import sarvam
from livekit.plugins.sarvam.models import BULBUL_V4_FLASH_SPEAKERS

from agent.safety_engine import RedFlagSafetyEngine
from agent.sarvam_adapter import (
    get_filler_line,
    get_greeting_line,
    resolve_tts_update_kwargs,
    resolve_voice_config,
)
from agent.state_machine import InMemoryStateStore, JourneyOrchestrator, JourneyState
from agent.tests.test_phase3 import FakeBackendClient
from agent.voice_agent import (
    SaarthiVoiceRunner,
    build_livekit_session_config,
    resolve_call_id_from_room_name,
)


def test_livekit_sarvam_config_and_real_sdk_objects(monkeypatch):
    monkeypatch.setenv("STT_MODEL", "saaras:v4")
    monkeypatch.setenv("TTS_MODEL", "bulbul:v4-flash")

    cfg_en = build_livekit_session_config("en")
    assert cfg_en["stt_kwargs"]["model"] == "saaras:v4"
    assert cfg_en["stt_kwargs"]["mode"] == "transcribe"
    assert cfg_en["tts_kwargs"]["model"] == "bulbul:v4-flash"
    assert cfg_en["tts_kwargs"]["target_language_code"] == "en-IN"
    assert cfg_en["tts_kwargs"]["speaker"] == "simran_en_customer"
    assert cfg_en["session_kwargs"]["vad"] is None
    assert cfg_en["session_kwargs"]["turn_handling"]["turn_detection"] == "stt"
    assert cfg_en["agent_kwargs"]["allow_interruptions"] is True

    for lang in ("en", "hinglish", "hi", "te"):
        cfg = resolve_voice_config(lang)
        assert cfg.speaker in BULBUL_V4_FLASH_SPEAKERS

    cfg_hi = resolve_voice_config("hi")
    assert cfg_hi.language_code == "hi-IN"
    assert cfg_hi.speaker == "ishita_hi_devotional"

    cfg_te = resolve_voice_config("te")
    assert cfg_te.language_code == "te-IN"
    assert cfg_te.speaker == "pooja_te_conversation"
    assert "ఒక్క" in get_filler_line("te")
    assert "హాస్పిటల్" in get_greeting_line("te")

    # Verify real installed livekit-plugins-sarvam & livekit-agents SDK construction + mid-call option switch
    stt_plugin = sarvam.STTRealtime(**cfg_en["stt_kwargs"], api_key="local-sdk-check-only")
    tts_plugin = sarvam.TTS(**cfg_en["tts_kwargs"], api_key="local-sdk-check-only")
    tts_plugin.update_options(**resolve_tts_update_kwargs("te"))
    assert tts_plugin._opts.speaker == "pooja_te_conversation"
    assert str(tts_plugin._opts.target_language_code) == "te-IN"

    lk_session = voice.AgentSession(**cfg_en["session_kwargs"])
    lk_agent = voice.Agent(
        instructions="Hospital operations receptionist",
        stt=stt_plugin,
        tts=tts_plugin,
        turn_handling=cfg_en["agent_kwargs"]["turn_handling"],
    )
    assert lk_session.turn_detection == "stt"
    assert lk_agent.allow_interruptions is True

    assert resolve_call_id_from_room_name("saarthi-call-dae48753-3d9e-4b08-95f7-94ee3683bbf1") == (
        "dae48753-3d9e-4b08-95f7-94ee3683bbf1"
    )
    assert resolve_call_id_from_room_name("ad-hoc-room") is None


@pytest.mark.asyncio
async def test_700ms_filler_barge_in_emergency_interrupt_and_takeover_mute():
    spoken: list[str] = []
    interrupts: list[str] = []
    muted_outputs: list[bool] = []
    published_events: list[dict] = []

    class SlowLLM:
        async def analyze_turn(self, utterance, session):
            await asyncio.sleep(0.85)  # Exceeds 700ms filler threshold
            return {"intent": "book_opd", "department_code": "ORTHO", "language": "hinglish"}

    async def speak(text: str) -> None:
        spoken.append(text)

    def interrupt() -> None:
        interrupts.append("interrupted")

    def mute_output() -> None:
        muted_outputs.append(True)

    async def publish_event(ev: dict) -> None:
        published_events.append(ev)

    orch = JourneyOrchestrator(
        safety_engine=RedFlagSafetyEngine(),
        backend=FakeBackendClient(),
        llm=SlowLLM(),
        store=InMemoryStateStore(),
    )
    runner = SaarthiVoiceRunner(
        orchestrator=orch,
        speak_fn=speak,
        interrupt_fn=interrupt,
        mute_output_fn=mute_output,
        event_publish_fn=publish_event,
    )

    res = await runner.handle_caller_turn("call-voice-1", "Hello, mujhe ortho chahiye", language="hinglish")
    assert len(spoken) == 2
    assert "check kar rahi hoon" in spoken[0]
    assert res.state == JourneyState.VERIFY

    # Interim red flag interrupts AI immediately BEFORE final STT / LLM processing
    interim_triggered = await runner.check_interim_red_flag("chest pain ho raha hai", language="hinglish")
    assert interim_triggered is True
    assert len(interrupts) >= 1

    # Emergency utterance cuts through normal flow, skips booking, triggers escalation, speaks fixed safety prompt
    em_res = await runner.handle_caller_turn(
        "call-voice-1",
        "chest mein bahut pressure aur pasina aa raha hai",
        language="hinglish",
    )
    assert em_res.escalated is True
    assert em_res.state == JourneyState.ESCALATE
    assert "108" in spoken[-1]
    assert any(ev.get("type") == "escalation" for ev in published_events)

    # Human takeover / nurse join -> interrupts, disables audio output, emits event, stops all further AI speech
    before_mute_count = len(spoken)
    await runner.mute_agent_for_takeover_async()
    assert muted_outputs == [True]
    assert any(ev.get("type") == "human_takeover" and ev.get("agent_muted") is True for ev in published_events)

    muted_res = await runner.handle_caller_turn("call-voice-1", "Hello nurse?", language="hinglish")
    assert muted_res.state == JourneyState.HUMAN_TAKEOVER
    assert muted_res.reply == ""
    assert len(spoken) == before_mute_count
