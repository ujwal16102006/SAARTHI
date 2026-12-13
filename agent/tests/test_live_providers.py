from __future__ import annotations

import os
import pytest

from agent.llm_client import check_openai_chat_connectivity
from agent.smallest_adapter import check_smallest_connectivity
from agent.tests.live_connectivity import check_sarvam_presence
from app.core.config import get_settings
from app.services.rag_service import check_openai_embeddings_connectivity


def _clear_live_env_overrides() -> None:
    get_settings.cache_clear()


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_openai_gpt6_luna_chat_connectivity():
    _clear_live_env_overrides()
    cfg = get_settings()
    if not cfg.effective_llm_api_key:
        pytest.skip("OPENAI_API_KEY / LLM_API_KEY is not saved in .env or environment yet")

    res = await check_openai_chat_connectivity(model="gpt-6-luna")
    assert res["configured"] is True
    assert res["ok"] is True, f"Live OpenAI chat connectivity failed: {res}"


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_openai_embeddings_3small_and_ada002_connectivity():
    _clear_live_env_overrides()
    cfg = get_settings()
    if not cfg.effective_embedding_api_key:
        pytest.skip("OPENAI_API_KEY is not saved in .env or environment yet")

    res_small = await check_openai_embeddings_connectivity(model="text-embedding-3-small", settings=cfg)
    assert res_small["ok"] is True, f"text-embedding-3-small connectivity failed: {res_small}"
    assert res_small["dimensions"] == 1536

    res_ada = await check_openai_embeddings_connectivity(model="text-embedding-ada-002", settings=cfg)
    assert res_ada["ok"] is True, f"text-embedding-ada-002 connectivity failed: {res_ada}"
    assert res_ada["dimensions"] == 1536


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_smallestai_waves_connectivity():
    _clear_live_env_overrides()
    cfg = get_settings()
    if not cfg.SMALLEST_API_KEY.strip() and not os.getenv("SMALLEST_API_KEY", "").strip():
        pytest.skip("SMALLEST_API_KEY is not saved in .env or environment yet")

    res = await check_smallest_connectivity()
    assert res["configured"] is True
    assert res["ok"] is True, f"Smallest AI Waves connectivity failed: {res}"
    assert res["audio_bytes"] > 0


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_sarvam_tts_connectivity():
    _clear_live_env_overrides()
    cfg = get_settings()
    if not cfg.SARVAM_API_KEY.strip():
        pytest.skip("SARVAM_API_KEY is not configured in .env")

    res = await check_sarvam_presence()
    assert res["ok"] is True, f"Sarvam TTS connectivity failed: {res}"


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_rag_positive_and_negative_calibration():
    _clear_live_env_overrides()
    cfg = get_settings()
    if not cfg.OPENAI_API_KEY.strip():
        pytest.skip("OPENAI_API_KEY is not configured in .env")

    from app.core.config import Settings
    from app.core.database import AsyncSessionFactory, engine
    from app.services.rag_service import ensure_approved_documents_indexed, query_approved_documents

    live_cfg = Settings(EMBEDDING_PROVIDER="openai", EMBEDDING_MODEL="text-embedding-3-small")
    try:
        async with AsyncSessionFactory() as db:
            await ensure_approved_documents_indexed(db, settings=live_cfg)

            positives = [
                ("Where is the Cardiology Department?", "CARDIO"),
                ("What are the MRI preparation instructions?", "RAD"),
                ("Where is the Orthopedics Department?", "ORTHO"),
            ]
            for query_text, expected_dept in positives:
                res = await query_approved_documents(db, query=query_text, settings=live_cfg)
                assert res.grounded is True, f"Expected grounded=True for {query_text}, got {res}"
                assert res.handoff_required is False
                assert res.score >= 0.42
                assert res.department_code == expected_dept

            negatives = [
                "What is the hospital CEO personal home address?",
                "What is the doctor's personal phone number?",
            ]
            for query_text in negatives:
                res = await query_approved_documents(db, query=query_text, settings=live_cfg)
                assert res.grounded is False, f"Expected grounded=False for {query_text}, got {res}"
                assert res.handoff_required is True
                assert res.score < 0.42
    finally:
        await engine.dispose()
