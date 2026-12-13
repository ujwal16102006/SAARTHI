from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
from typing import Any, Awaitable, Callable
from uuid import UUID

from agent.backend_client import HttpHospitalBackendClient, RedisStateStore
from agent.llm_client import OpenAICompatibleLLMExtractor
from agent.safety_engine import RedFlagSafetyEngine
from agent.sarvam_adapter import (
    get_filler_line,
    get_greeting_line,
    normalize_language_key,
    resolve_tts_update_kwargs,
    resolve_voice_config,
)
from agent.smallest_adapter import (
    build_smallest_stt_kwargs,
    build_smallest_tts_kwargs,
    resolve_smallest_tts_update_kwargs,
)
from agent.state_machine import JourneyOrchestrator, JourneyState, TurnResult

logger = logging.getLogger("saarthi.voice_agent")

FILLER_THRESHOLD_SEC = 0.700
_UUID_RE = re.compile(
    r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
)


def load_root_dotenv() -> None:
    """Load unset variables from root .env when running python -m agent.voice_agent standalone."""
    from pathlib import Path

    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        s = raw.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        key = k.strip()
        val = v.strip()
        if val and not os.environ.get(key):
            os.environ[key] = val


def resolve_call_id_from_room_name(room_name: str | None) -> str | None:
    if not room_name:
        return None
    if room_name.startswith("saarthi-call-"):
        candidate = room_name.removeprefix("saarthi-call-")
        try:
            return str(UUID(candidate))
        except ValueError:
            pass
    match = _UUID_RE.search(room_name)
    if match:
        try:
            return str(UUID(match.group(1)))
        except ValueError:
            return None
    return None


def resolve_voice_providers(
    *,
    voice_provider: str | None = None,
    stt_provider: str | None = None,
    tts_provider: str | None = None,
) -> tuple[str, str]:
    """Resolve STT & TTS providers independently (defaulting both to VOICE_PROVIDER / 'sarvam')."""
    base = (voice_provider or os.getenv("VOICE_PROVIDER", "sarvam") or "sarvam").strip().lower()
    if base not in ("sarvam", "smallestai"):
        raise ValueError(f"Unsupported VOICE_PROVIDER '{base}'. Supported: sarvam, smallestai")
    resolved_stt = (stt_provider or os.getenv("STT_PROVIDER", "") or base).strip().lower()
    resolved_tts = (tts_provider or os.getenv("TTS_PROVIDER", "") or base).strip().lower()
    for label, val in (("STT_PROVIDER", resolved_stt), ("TTS_PROVIDER", resolved_tts)):
        if val not in ("sarvam", "smallestai"):
            raise ValueError(f"Unsupported {label} '{val}'. Supported: sarvam, smallestai")
    return resolved_stt, resolved_tts


def build_livekit_session_config(
    language: str = "en",
    *,
    voice_provider: str | None = None,
    stt_provider: str | None = None,
    tts_provider: str | None = None,
) -> dict[str, Any]:
    """
    Build LiveKit AgentSession + configured STT/TTS kwargs ('sarvam' or 'smallestai'):
    - Sarvam default: saaras:v4 STTRealtime + bulbul:v4-flash TTS
    - Smallest AI adapter: pulse STT + lightning_v3.1_pro / lightning_v3.1 TTS
    - Session: vad=None, turn_handling={'turn_detection': 'stt', 'interruption': {'enabled': True}}
    """
    resolved_stt, resolved_tts = resolve_voice_providers(
        voice_provider=voice_provider,
        stt_provider=stt_provider,
        tts_provider=tts_provider,
    )

    if resolved_stt == "smallestai":
        stt_kwargs = build_smallest_stt_kwargs(language)
    else:
        voice = resolve_voice_config(language)
        stt_kwargs = {
            "language": "auto",
            "model": voice.stt_model,
            "mode": "transcribe",
            "stream_type": "fast",
        }

    if resolved_tts == "smallestai":
        tts_kwargs = build_smallest_tts_kwargs(language)
    else:
        voice = resolve_voice_config(language)
        tts_kwargs = {
            "target_language_code": voice.language_code,
            "model": voice.tts_model,
            "speaker": voice.speaker,
        }

    return {
        "stt_provider": resolved_stt,
        "tts_provider": resolved_tts,
        "stt_kwargs": stt_kwargs,
        "tts_kwargs": tts_kwargs,
        "session_kwargs": {
            "vad": None,
            "turn_handling": {"turn_detection": "stt", "interruption": {"enabled": True}},
        },
        "agent_kwargs": {
            "allow_interruptions": True,
            "turn_handling": {"interruption": {"enabled": True}},
        },
    }


class SaarthiVoiceRunner:
    """
    Coordinates voice/text turns with 700ms filler line, barge-in interruption state,
    pre-LLM emergency interruption, backend /agent/turn sync, and AI speech muting
    on HUMAN_TAKEOVER / nurse join.
    """

    def __init__(
        self,
        *,
        orchestrator: JourneyOrchestrator,
        speak_fn: Callable[[str], Awaitable[Any]] | None = None,
        interrupt_fn: Callable[[], Awaitable[Any] | None] | None = None,
        mute_output_fn: Callable[[], Awaitable[Any] | None] | None = None,
        language_change_fn: Callable[[str], Awaitable[Any] | None] | None = None,
        event_publish_fn: Callable[[dict[str, Any]], Awaitable[Any] | None] | None = None,
        backend_client: HttpHospitalBackendClient | None = None,
    ) -> None:
        self.orchestrator = orchestrator
        self.speak_fn = speak_fn
        self.interrupt_fn = interrupt_fn
        self.mute_output_fn = mute_output_fn
        self.language_change_fn = language_change_fn
        self.event_publish_fn = event_publish_fn
        self.backend_client = backend_client
        self.muted_for_human_takeover = False
        self.speaking_interrupted = False
        self._turn_lock = asyncio.Lock()
        self._turn_generation = 0
        self._interim_emergency_interrupt_sent = False
        self._last_tts_language: str | None = None

    async def _invoke_cb(self, fn: Callable[..., Any] | None, *args: Any) -> None:
        if fn is None:
            return
        res = fn(*args)
        if asyncio.iscoroutine(res) or hasattr(res, "__await__"):
            await res

    def handle_barge_in(self) -> None:
        """Called when STT/LiveKit signals caller barge-in while agent is speaking."""
        self.speaking_interrupted = True

    def mute_agent_for_takeover(self) -> None:
        """Stops AI speech immediately when supervisor takes over or nurse joins."""
        self.muted_for_human_takeover = True
        self.speaking_interrupted = True

    async def mute_agent_for_takeover_async(self) -> None:
        """Async helper that mutes runner state, interrupts live TTS playback, and disables audio output."""
        self.mute_agent_for_takeover()
        await self._invoke_cb(self.interrupt_fn)
        await self._invoke_cb(self.mute_output_fn)
        await self._invoke_cb(
            self.event_publish_fn,
            {"type": "human_takeover", "agent_muted": True, "current_state": "HUMAN_TAKEOVER"},
        )

    async def check_interim_red_flag(self, transcript: str, language: str = "en") -> bool:
        """
        Pre-LLM deterministic red-flag check executed on interim STT captions so an active
        normal reply is interrupted immediately before waiting for STT endpointing.
        """
        if self.muted_for_human_takeover or self._interim_emergency_interrupt_sent:
            return False
        if not transcript or len(transcript.strip()) < 4:
            return False
        det = self.orchestrator.safety.evaluate_utterance(transcript, language=language)
        if det.triggered:
            self._interim_emergency_interrupt_sent = True
            self.speaking_interrupted = True
            await self._invoke_cb(self.interrupt_fn)
            return True
        return False

    async def _run_turn_core(
        self,
        call_id: str,
        utterance: str,
        language: str,
    ) -> tuple[TurnResult, str]:
        """Run turn via FastAPI /api/v1/agent/turn when live UUID & client are available, else local orchestrator."""
        is_uuid = False
        try:
            UUID(call_id)
            is_uuid = True
        except ValueError:
            is_uuid = False

        if self.backend_client is not None and is_uuid:
            try:
                api_res = await self.backend_client.process_agent_turn(
                    call_id=call_id,
                    utterance=utterance,
                    language=language,
                    latency_mode="audio",
                )
                if api_res.get("agent_muted"):
                    self.mute_agent_for_takeover()
                detected_lang = language
                state_enum = JourneyState(api_res.get("current_state", "CLASSIFY"))
                res = TurnResult(
                    reply=str(api_res.get("reply", "")),
                    state=state_enum,
                    escalated=bool(api_res.get("escalated", False)),
                    booked_appointment_id=(
                        str(api_res["booked_appointment_id"]) if api_res.get("booked_appointment_id") else None
                    ),
                    blocked_booking=bool(api_res.get("escalated", False) or api_res.get("agent_muted", False)),
                )
                # Keep Redis checkpoint synced
                session = await self.orchestrator.resume_or_create(call_id, language=detected_lang)
                session.current_state = res.state
                session.is_escalated = res.escalated
                await self.orchestrator.store.save_state(call_id, session.to_dict())
                return res, normalize_language_key(detected_lang)
            except Exception as exc:
                logger.warning("Backend /agent/turn failed (%s); falling back to local orchestrator", exc)

        session = await self.orchestrator.resume_or_create(call_id, language=language)
        result = await self.orchestrator.process_utterance(session, utterance)
        return result, normalize_language_key(session.language)

    async def handle_caller_turn(self, call_id: str, utterance: str, language: str = "en") -> TurnResult:
        self._interim_emergency_interrupt_sent = False
        if self.muted_for_human_takeover:
            session = await self.orchestrator.resume_or_create(call_id, language=language)
            return TurnResult(
                reply="",
                state=JourneyState.HUMAN_TAKEOVER,
                escalated=session.is_escalated,
                blocked_booking=True,
            )

        # Emergency red-flag check runs immediately BEFORE acquiring turn lock so any
        # currently speaking non-emergency TTS playback is interrupted right away.
        pre_safety = self.orchestrator.safety.evaluate_utterance(utterance, language=language)
        if pre_safety.triggered:
            await self._invoke_cb(self.interrupt_fn)

        async with self._turn_lock:
            self._turn_generation += 1
            my_gen = self._turn_generation
            if self.muted_for_human_takeover:
                session = await self.orchestrator.resume_or_create(call_id, language=language)
                return TurnResult(
                    reply="",
                    state=JourneyState.HUMAN_TAKEOVER,
                    escalated=session.is_escalated,
                    blocked_booking=True,
                )

            self.speaking_interrupted = False
            session = await self.orchestrator.resume_or_create(call_id, language=language)

            filler_sent = False
            task = asyncio.create_task(self._run_turn_core(call_id, utterance, session.language or language))
            done, _ = await asyncio.wait({task}, timeout=FILLER_THRESHOLD_SEC)
            if not done and self.speak_fn and not self.muted_for_human_takeover and not pre_safety.triggered:
                filler_sent = True
                await self.speak_fn(get_filler_line(session.language))

            result, resolved_lang = await task

            if self.muted_for_human_takeover or result.state == JourneyState.HUMAN_TAKEOVER:
                return TurnResult(
                    reply="",
                    state=JourneyState.HUMAN_TAKEOVER,
                    escalated=True,
                    blocked_booking=True,
                )

            if my_gen != self._turn_generation and not result.escalated:
                return result

            if resolved_lang != self._last_tts_language:
                self._last_tts_language = resolved_lang
                await self._invoke_cb(self.language_change_fn, resolved_lang)

            await self._invoke_cb(
                self.event_publish_fn,
                {
                    "type": "escalation" if result.escalated else "turn_update",
                    "call_id": call_id,
                    "current_state": result.state.value,
                    "escalated": result.escalated,
                    "reply": result.reply,
                    "language": resolved_lang,
                },
            )

            # Emergency escalation always cuts through non-emergency interruption unless muted by human
            should_speak = bool(
                result.reply
                and self.speak_fn
                and not self.muted_for_human_takeover
                and (result.escalated or not self.speaking_interrupted)
            )
            if should_speak and self.speak_fn:
                if result.escalated:
                    await self._invoke_cb(self.interrupt_fn)
                await self.speak_fn(result.reply)
            elif filler_sent and self.muted_for_human_takeover:
                return TurnResult(
                    reply="",
                    state=JourneyState.HUMAN_TAKEOVER,
                    escalated=True,
                    blocked_booking=True,
                )
            return result


def run_livekit_worker() -> None:  # pragma: no cover — invoked when LiveKit/Sarvam keys are configured
    import threading
    import time
    import redis as sync_redis
    import redis.asyncio as aioredis
    from livekit.agents import JobContext, WorkerOptions, cli
    from livekit.agents.llm import StopResponse
    from livekit.agents.voice import Agent, AgentSession
    from livekit.agents.voice.room_io import RoomOptions
    from livekit.plugins import sarvam

    stop_hb = threading.Event()

    def _heartbeat_loop() -> None:
        r_url = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
        client = sync_redis.Redis.from_url(r_url, encoding="utf-8", decode_responses=True)
        while not stop_hb.is_set():
            with contextlib.suppress(Exception):
                client.set("saarthi:worker:heartbeat", "1", ex=15)
            stop_hb.wait(5.0)
        with contextlib.suppress(Exception):
            client.delete("saarthi:worker:heartbeat")
            client.close()

    hb_thread = threading.Thread(target=_heartbeat_loop, daemon=True)
    hb_thread.start()

    async def entrypoint(ctx: JobContext) -> None:
        redis_url = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
        redis_client = aioredis.from_url(redis_url, encoding="utf-8", decode_responses=True)
        store = RedisStateStore(redis_url=redis_url)
        backend = HttpHospitalBackendClient(
            base_url=os.getenv("API_BASE_URL", os.getenv("BACKEND_INTERNAL_URL", "http://127.0.0.1:8000"))
        )
        safety_engine = RedFlagSafetyEngine()
        llm_extractor = OpenAICompatibleLLMExtractor()
        orch = JourneyOrchestrator(
            safety_engine=safety_engine,
            backend=backend,
            llm=llm_extractor,
            store=store,
        )

        room_name = ctx.room.name or ""
        call_id = resolve_call_id_from_room_name(room_name)
        if not call_id:
            mapped = await redis_client.get(f"saarthi:room:{room_name}")
            if mapped:
                call_id = mapped
        if not call_id:
            created = await backend.create_call(caller_phone="WebRTC Caller", language="en")
            call_id = str(created["id"])

        initial_language = "en"
        initial_muted = (await redis_client.get(f"saarthi:call:{call_id}:mute")) == "1"
        try:
            call_meta = await backend.get_call(call_id)
            initial_language = normalize_language_key(call_meta.get("language", "en"))
            if call_meta.get("current_state") == "HUMAN_TAKEOVER":
                initial_muted = True
        except Exception:
            pass

        cfg = build_livekit_session_config(initial_language)
        if cfg["stt_provider"] == "smallestai":
            from livekit.plugins import smallestai

            stt_plugin = smallestai.STT(**cfg["stt_kwargs"], api_key=os.getenv("SMALLEST_API_KEY"))
        else:
            stt_plugin = sarvam.STTRealtime(**cfg["stt_kwargs"], api_key=os.getenv("SARVAM_API_KEY"))

        if cfg["tts_provider"] == "smallestai":
            from livekit.plugins import smallestai

            tts_plugin = smallestai.TTS(**cfg["tts_kwargs"], api_key=os.getenv("SMALLEST_API_KEY"))
        else:
            tts_plugin = sarvam.TTS(**cfg["tts_kwargs"], api_key=os.getenv("SARVAM_API_KEY"))
        session = AgentSession(**cfg["session_kwargs"])

        async def _publish_room_event(payload: dict[str, Any]) -> None:
            try:
                if ctx.room and ctx.room.local_participant:
                    await ctx.room.local_participant.publish_data(
                        json.dumps(payload),
                        reliable=True,
                        topic="saarthi.events",
                    )
            except Exception as exc:
                logger.debug("publish_data skipped for %s: %s", room_name, exc)

        async def _interrupt_speech() -> None:
            with contextlib.suppress(Exception):
                await session.interrupt(force=True)

        async def _mute_livekit_audio_output() -> None:
            with contextlib.suppress(Exception):
                session.output.set_audio_enabled(False)
                session.input.set_audio_enabled(False)
            with contextlib.suppress(Exception):
                lp = ctx.room.local_participant
                if lp:
                    for pub in list(lp.track_publications.values()):
                        if getattr(pub, "track", None) is not None:
                            await lp.unpublish_track(pub.sid)

        async def _update_tts_language(lang_key: str) -> None:
            with contextlib.suppress(Exception):
                if cfg["tts_provider"] == "smallestai":
                    tts_plugin.update_options(**resolve_smallest_tts_update_kwargs(lang_key))
                else:
                    tts_plugin.update_options(**resolve_tts_update_kwargs(lang_key))

        runner = SaarthiVoiceRunner(
            orchestrator=orch,
            speak_fn=lambda text: session.say(text),
            interrupt_fn=_interrupt_speech,
            mute_output_fn=_mute_livekit_audio_output,
            language_change_fn=_update_tts_language,
            event_publish_fn=_publish_room_event,
            backend_client=backend,
        )
        if initial_muted:
            runner.mute_agent_for_takeover()

        class SaarthiLiveKitAgent(Agent):
            def __init__(self) -> None:
                super().__init__(
                    instructions=(
                        "You are Saarthi, a non-diagnostic hospital operations receptionist at "
                        "Demo Multi-Specialty Hospital. Never diagnose or advise treatment."
                    ),
                    stt=stt_plugin,
                    tts=tts_plugin,
                    turn_handling=cfg["agent_kwargs"]["turn_handling"],
                )

            async def on_enter(self) -> None:
                if not runner.muted_for_human_takeover:
                    greeting = get_greeting_line(initial_language)
                    await _publish_room_event(
                        {
                            "type": "turn_update",
                            "call_id": call_id,
                            "current_state": "GREETING",
                            "reply": greeting,
                            "language": initial_language,
                        }
                    )
                    await session.say(greeting, allow_interruptions=True)
                else:
                    await _mute_livekit_audio_output()

            async def on_user_turn_completed(self, turn_ctx: Any, new_message: Any) -> None:
                transcript = (getattr(new_message, "text_content", None) or "").strip()
                if not transcript or runner.muted_for_human_takeover:
                    raise StopResponse()
                await runner.handle_caller_turn(call_id, transcript, language=initial_language)
                raise StopResponse()

        @session.on("user_input_transcribed")
        def _on_transcribed(ev: Any) -> None:
            transcript = (getattr(ev, "transcript", "") or "").strip()
            if not transcript or runner.muted_for_human_takeover:
                return
            is_final = bool(getattr(ev, "is_final", False))
            asyncio.create_task(
                _publish_room_event(
                    {
                        "type": "caller_transcript",
                        "call_id": call_id,
                        "text": transcript,
                        "is_final": is_final,
                    }
                )
            )
            if not is_final:
                asyncio.create_task(runner.check_interim_red_flag(transcript, language=initial_language))

        @ctx.room.on("data_received")
        def _on_room_data(packet: Any) -> None:
            try:
                raw = bytes(getattr(packet, "data", b"")).decode("utf-8")
                msg = json.loads(raw)
                if msg.get("type") == "human_takeover" and (
                    not msg.get("call_id") or str(msg.get("call_id")) == call_id
                ):
                    asyncio.create_task(runner.mute_agent_for_takeover_async())
            except Exception:
                pass

        async def _watch_redis_takeover() -> None:
            pubsub = redis_client.pubsub()
            await pubsub.subscribe("saarthi:events")
            try:
                while not runner.muted_for_human_takeover:
                    mute_flag = await redis_client.get(f"saarthi:call:{call_id}:mute")
                    if mute_flag == "1":
                        await runner.mute_agent_for_takeover_async()
                        return
                    msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=0.5)
                    if msg and msg.get("data"):
                        with contextlib.suppress(Exception):
                            ev = json.loads(str(msg["data"]))
                            if ev.get("type") == "human_takeover" and str(ev.get("call_id")) == call_id:
                                await runner.mute_agent_for_takeover_async()
                                return
                    await asyncio.sleep(0.1)
            except asyncio.CancelledError:
                pass
            finally:
                with contextlib.suppress(Exception):
                    await pubsub.unsubscribe("saarthi:events")
                    await pubsub.aclose()

        watcher_task = asyncio.create_task(_watch_redis_takeover())
        agent = SaarthiLiveKitAgent()
        try:
            await session.start(
                agent=agent,
                room=ctx.room,
                room_options=RoomOptions(close_on_disconnect=False),
            )
        finally:
            watcher_task.cancel()
            with contextlib.suppress(Exception):
                await watcher_task
            await store.close()
            await redis_client.aclose()

    try:
        cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint))
    finally:
        stop_hb.set()
        hb_thread.join(timeout=1.0)


if __name__ == "__main__":  # pragma: no cover
    load_root_dotenv()
    stt_p, tts_p = resolve_voice_providers()
    needs_sarvam = stt_p == "sarvam" or tts_p == "sarvam"
    needs_smallest = stt_p == "smallestai" or tts_p == "smallestai"
    if not os.getenv("LIVEKIT_URL"):
        raise SystemExit("LIVEKIT_URL must be set in .env to start the live voice worker.")
    if needs_sarvam and not os.getenv("SARVAM_API_KEY"):
        raise SystemExit("SARVAM_API_KEY must be set in .env when Sarvam STT/TTS is enabled.")
    if needs_smallest and not os.getenv("SMALLEST_API_KEY"):
        raise SystemExit("SMALLEST_API_KEY must be set in .env when Smallest AI STT/TTS is enabled.")
    run_livekit_worker()
