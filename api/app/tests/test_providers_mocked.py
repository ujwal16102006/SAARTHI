from __future__ import annotations

import json
import logging

import httpx
import pytest
from livekit.agents import voice
from livekit.plugins import sarvam, smallestai
from sqlalchemy import text

from agent.llm_client import OpenAICompatibleLLMExtractor
from agent.safety_engine import RedFlagSafetyEngine
from agent.smallest_adapter import (
    SMALLEST_BASE_URL,
    build_smallest_stt_kwargs,
    build_smallest_tts_kwargs,
    resolve_smallest_tts_update_kwargs,
    resolve_smallest_voice_config,
    synthesize_speech_rest,
    transcribe_audio_rest,
)
from agent.state_machine import CallSessionState
from agent.voice_agent import build_livekit_session_config, resolve_voice_providers
from app.core.config import Settings, get_settings
from app.core.database import AsyncSessionFactory, engine
from app.services.rag_service import (
    EMBEDDING_DIM,
    ensure_approved_documents_indexed,
    generate_embedding,
    query_approved_documents,
    resolve_embedding_config,
)


@pytest.mark.asyncio
async def test_mocked_openai_gpt6_luna_extraction_and_safety_preserved(monkeypatch, caplog):
    captured: list[dict] = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            captured.append({"url": url, "headers": headers, "json": json})
            return httpx.Response(
                200,
                json={
                    "model": "gpt-6-luna",
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    '{"intent":"book_opd","department_code":"ORTHO","modality":"OPD",'
                                    '"language":"hinglish","risk_label":"LOW","risk_score":0.1,"risk_unsure":false}'
                                )
                            }
                        }
                    ],
                },
            )

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-fake-openai-1234567890")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-6-luna")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    with caplog.at_level(logging.INFO):
        extractor = OpenAICompatibleLLMExtractor()
        assert extractor.is_configured is True
        assert extractor.model == "gpt-6-luna"

        parsed = await extractor.analyze_turn(
            "Mujhe ortho OPD appointment chahiye",
            CallSessionState(call_id="call-gpt-1", language="hinglish"),
        )
        assert parsed["department_code"] == "ORTHO"
        assert extractor.last_provider_used == "openai_compatible:gpt-6-luna"

    assert captured[0]["url"] == "https://api.openai.com/v1/chat/completions"
    assert captured[0]["json"]["model"] == "gpt-6-luna"
    assert captured[0]["headers"]["Authorization"] == "Bearer sk-test-fake-openai-1234567890"
    # Secret key must never appear in logs
    assert "sk-test-fake-openai-1234567890" not in caplog.text

    # Deterministic red flag still fires pre-LLM and blocks low risk from lowering urgency
    safety = RedFlagSafetyEngine()
    det = safety.evaluate_utterance("chest pain and sweating", language="en")
    combined = safety.combine_with_llm_risk(det, llm_risk_label="LOW", llm_risk_score=0.05)
    assert combined.triggered is True
    assert combined.urgency == "HIGH"


@pytest.mark.asyncio
async def test_mocked_openai_embeddings_3small_and_ada002_pgvector_1536_compatibility(monkeypatch):
    seen_payloads: list[dict] = []

    def _deterministic_1536(text_input: str) -> list[float]:
        vec = [0.0] * 1536
        low = text_input.lower()
        if "mri" in low or "fast" in low or "radiology" in low:
            vec[0] = 1.0
        elif "ceo" in low or "address" in low:
            vec[1] = 1.0
        else:
            vec[2] = 1.0
        return vec

    class FakeEmbedClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            seen_payloads.append({"url": url, "json": json})
            return httpx.Response(
                200,
                json={"data": [{"embedding": _deterministic_1536(json["input"])}]},
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeEmbedClient)

    # 1. Verify pgvector column in Postgres is vector(1536)
    async with AsyncSessionFactory() as db:
        col_type = (
            await db.execute(
                text(
                    "SELECT format_type(a.atttypid, a.atttypmod) "
                    "FROM pg_attribute a JOIN pg_class c ON a.attrelid = c.oid "
                    "WHERE c.relname = 'approved_documents' AND a.attname = 'embedding'"
                )
            )
        ).scalar_one()
        assert col_type == "vector(1536)"

    # 2. Verify dimension mismatch guard rejects != 1536 cleanly before querying DB
    bad_cfg = Settings(_env_file=None, EMBEDDING_DIMENSIONS=384)
    with pytest.raises(ValueError, match="vector\\(1536\\)"):
        resolve_embedding_config(bad_cfg)

    # 3. Verify text-embedding-3-small sends dimensions=1536 and indexes cleanly into pgvector
    cfg_small = Settings(
        _env_file=None,
        OPENAI_API_KEY="sk-test-embed-small",
        EMBEDDING_PROVIDER="openai",
        EMBEDDING_MODEL="text-embedding-3-small",
        EMBEDDING_DIMENSIONS=1536,
    )
    vec_s, model_s = await generate_embedding("MRI prep guidelines", settings=cfg_small, strict_live=True)
    assert len(vec_s) == EMBEDDING_DIM == 1536
    assert model_s == "text-embedding-3-small"
    assert seen_payloads[-1]["json"]["dimensions"] == 1536

    # 4. Verify alternative text-embedding-ada-002 does NOT send dimensions param and works with vector(1536)
    cfg_ada = Settings(
        _env_file=None,
        OPENAI_API_KEY="sk-test-embed-ada",
        EMBEDDING_PROVIDER="openai",
        EMBEDDING_MODEL="text-embedding-ada-002",
        EMBEDDING_DIMENSIONS=1536,
    )
    vec_a, model_a = await generate_embedding("MRI prep guidelines", settings=cfg_ada, strict_live=True)
    assert len(vec_a) == 1536
    assert model_a == "text-embedding-ada-002"
    assert "dimensions" not in seen_payloads[-1]["json"]

    # 5. Re-index with mocked text-embedding-3-small, query grounded vs ungrounded, then restore local seed
    async with AsyncSessionFactory() as db:
        await ensure_approved_documents_indexed(db, settings=cfg_small)
        hit = await query_approved_documents(
            db, query="Can I eat before MRI?", department_code="RAD", settings=cfg_small
        )
        assert hit.grounded is True
        assert hit.embedding_model == "text-embedding-3-small"
        miss = await query_approved_documents(
            db, query="What is the CEO home address?", settings=cfg_small
        )
        assert miss.grounded is False
        assert miss.handoff_required is True

        # Restore local-multilingual-1536 seed state for clean offline test suite isolation
        local_cfg = Settings(_env_file=None, EMBEDDING_PROVIDER="local", EMBEDDING_DIMENSIONS=1536)
        await ensure_approved_documents_indexed(db, settings=local_cfg)
    await engine.dispose()


@pytest.mark.asyncio
async def test_smallestai_separate_adapter_and_sarvam_preservation(monkeypatch):
    # 1. Default provider preserves Sarvam STT & TTS untouched
    monkeypatch.setenv("VOICE_PROVIDER", "sarvam")
    monkeypatch.delenv("STT_PROVIDER", raising=False)
    monkeypatch.delenv("TTS_PROVIDER", raising=False)
    assert resolve_voice_providers() == ("sarvam", "sarvam")
    sarvam_cfg = build_livekit_session_config("en")
    assert sarvam_cfg["stt_provider"] == "sarvam"
    assert sarvam_cfg["tts_provider"] == "sarvam"
    assert sarvam_cfg["stt_kwargs"]["model"] == "saaras:v4"
    assert sarvam_cfg["tts_kwargs"]["model"] == "bulbul:v4-flash"

    # Real Sarvam SDK plugins construct cleanly
    s_stt = sarvam.STTRealtime(**sarvam_cfg["stt_kwargs"], api_key="local-sarvam-key")
    s_tts = sarvam.TTS(**sarvam_cfg["tts_kwargs"], api_key="local-sarvam-key")
    assert s_stt.model == "saaras:v4"
    assert s_tts.model == "bulbul:v4-flash"

    # 2. Switching VOICE_PROVIDER=smallestai constructs real Smallest AI LiveKit plugins
    monkeypatch.setenv("VOICE_PROVIDER", "smallestai")
    monkeypatch.setenv("SMALLEST_TTS_MODEL", "lightning_v3.1_pro")
    monkeypatch.setenv("SMALLEST_STT_MODEL", "pulse")
    assert resolve_voice_providers() == ("smallestai", "smallestai")
    sm_cfg = build_livekit_session_config("hinglish")
    assert sm_cfg["stt_provider"] == "smallestai"
    assert sm_cfg["tts_provider"] == "smallestai"
    assert sm_cfg["stt_kwargs"]["model"] == "pulse"
    assert sm_cfg["stt_kwargs"]["language"] == "multi"
    assert sm_cfg["tts_kwargs"]["model"] == "lightning_v3.1_pro"
    assert sm_cfg["tts_kwargs"]["voice_id"] == "meher"

    sm_stt = smallestai.STT(**build_smallest_stt_kwargs("en"), api_key="local-smallest-key")
    sm_tts = smallestai.TTS(**build_smallest_tts_kwargs("hi"), api_key="local-smallest-key")
    sm_tts.update_options(**resolve_smallest_tts_update_kwargs("en"))
    lk_sess = voice.AgentSession(**sm_cfg["session_kwargs"])
    lk_agent = voice.Agent(
        instructions="Saarthi Smallest AI voice agent",
        stt=sm_stt,
        tts=sm_tts,
        turn_handling=sm_cfg["agent_kwargs"]["turn_handling"],
    )
    assert lk_sess.turn_detection == "stt"
    assert lk_agent.allow_interruptions is True

    # Verify lightning_v3.1 supports explicit 'te' code vs lightning_v3.1_pro 'auto'
    monkeypatch.setenv("SMALLEST_TTS_MODEL", "lightning_v3.1")
    te_cfg = resolve_smallest_voice_config("te")
    assert te_cfg.tts_language == "te"
    assert te_cfg.voice_id == "sophia"

    # 3. Verify Smallest AI REST TTS & STT endpoint paths and bearer auth via mocked httpx
    rest_calls: list[dict] = []

    class FakeSmallestClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, params=None, headers=None, json=None, content=None):
            rest_calls.append({"url": url, "params": params, "headers": headers, "json": json})
            if url.endswith("/tts"):
                return httpx.Response(200, content=b"RIFF_FAKE_WAV")
            return httpx.Response(200, json={"transcription": "I need an ortho slot"})

    monkeypatch.setattr(httpx, "AsyncClient", FakeSmallestClient)
    wav = await synthesize_speech_rest("Hello", language="en", api_key="sm_fake_key")
    assert wav == b"RIFF_FAKE_WAV"
    assert rest_calls[-1]["url"] == f"{SMALLEST_BASE_URL}/tts"
    assert rest_calls[-1]["headers"]["Authorization"] == "Bearer sm_fake_key"

    stt_res = await transcribe_audio_rest(b"PCM", language="en", api_key="sm_fake_key")
    assert stt_res["transcription"] == "I need an ortho slot"
    assert rest_calls[-1]["url"] == f"{SMALLEST_BASE_URL}/stt/"
    assert rest_calls[-1]["params"]["model"] == "pulse"


@pytest.mark.asyncio
async def test_runtime_agent_turn_routes_through_gpt6_luna_and_openai_embeddings(
    client, clean_calls, isolated_offline_providers, monkeypatch
):
    from agent.voice_agent import load_root_dotenv

    monkeypatch.setenv("SAARTHI_DOTENV_CHECK", "")
    load_root_dotenv()
    real_async_client_cls = httpx.AsyncClient
    openai_calls: list[str] = []

    def _embed_1536(text_input: str) -> list[float]:
        vec = [0.0] * 1536
        if "ortho" in text_input.lower() or "lift bank" in text_input.lower() or "wing b" in text_input.lower():
            vec[0] = 1.0
        else:
            vec[1] = 1.0
        return vec

    class MockOpenAIRouter:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            openai_calls.append(url)
            if url.endswith("/chat/completions"):
                return httpx.Response(
                    200,
                    json={
                        "model": "gpt-6-luna",
                        "choices": [
                            {
                                "message": {
                                    "content": (
                                        '{"intent":"prep_question","department_code":"ORTHO",'
                                        '"language":"en","risk_label":"LOW","risk_score":0.05,"risk_unsure":false}'
                                    )
                                }
                            }
                        ],
                    },
                )
            if url.endswith("/embeddings"):
                return httpx.Response(
                    200,
                    json={"data": [{"embedding": _embed_1536(json["input"])}]},
                )
            raise AssertionError(f"Unexpected external URL called in mocked test: {url}")

    monkeypatch.setenv("OPENAI_API_KEY", "sk-runtime-mock-1234567890")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-6-luna")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "openai")
    monkeypatch.setenv("EMBEDDING_MODEL", "text-embedding-3-small")
    monkeypatch.setenv("EMBEDDING_DIMENSIONS", "1536")
    get_settings.cache_clear()
    monkeypatch.setattr(httpx, "AsyncClient", MockOpenAIRouter)

    try:
        call_resp = await client.post("/api/v1/calls", json={"caller_phone": "+919800000412", "language": "en"})
        assert call_resp.status_code == 201
        call_id = call_resp.json()["id"]

        turn = await client.post(
            "/api/v1/agent/turn",
            json={"call_id": call_id, "utterance": "Where is Orthopedics OPD located?"},
        )
        assert turn.status_code == 200
        body = turn.json()
        assert body["rag_grounded"] is True
        assert "1st Floor, Wing B" in body["reply"]
        assert "https://api.openai.com/v1/chat/completions" in openai_calls
        assert "https://api.openai.com/v1/embeddings" in openai_calls
    finally:
        monkeypatch.setattr(httpx, "AsyncClient", real_async_client_cls)
        monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
        get_settings.cache_clear()
        async with AsyncSessionFactory() as db:
            local_cfg = Settings(_env_file=None, EMBEDDING_PROVIDER="local", EMBEDDING_DIMENSIONS=1536)
            await ensure_approved_documents_indexed(db, settings=local_cfg)
