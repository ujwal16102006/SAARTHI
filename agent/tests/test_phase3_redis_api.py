from __future__ import annotations

import httpx
import pytest

from agent.backend_client import HttpHospitalBackendClient, RedisStateStore
from agent.llm_client import RuleBasedMockLLMExtractor
from agent.safety_engine import RedFlagSafetyEngine
from agent.state_machine import JourneyOrchestrator, JourneyState


@pytest.mark.asyncio
async def test_redis_checkpoint_and_retry_once_fallback(monkeypatch):
    store = RedisStateStore()
    orch = JourneyOrchestrator(
        safety_engine=RedFlagSafetyEngine(),
        backend=HttpHospitalBackendClient(),
        llm=RuleBasedMockLLMExtractor(),
        store=store,
    )
    try:
        sess = await orch.resume_or_create("phase3-redis-test-1", language="hinglish", caller_phone="+919800000412")
        sess.department_code = "ORTHO"
        sess.transition(JourneyState.VERIFY, "checkpoint_test")
        await store.save_state("phase3-redis-test-1", sess.to_dict())

        restored = await orch.resume_or_create("phase3-redis-test-1")
        assert restored.current_state == JourneyState.VERIFY
        assert restored.department_code == "ORTHO"
        assert restored.caller_phone == "+919800000412"
    finally:
        await store._client.delete("saarthi:agent:session:phase3-redis-test-1")
        await store.close()

    # Verify HttpHospitalBackendClient retries once on transient timeout / 5xx
    attempts = 0

    class MockResp:
        def __init__(self, code: int, payload: dict):
            self.status_code = code
            self._payload = payload

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("err", request=httpx.Request("GET", "http://x"), response=httpx.Response(self.status_code))

        def json(self) -> dict:
            return self._payload

    async def fake_request(self, method, path, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ReadTimeout("simulated timeout")
        return MockResp(200, {"ok": True})

    monkeypatch.setattr(httpx.AsyncClient, "request", fake_request)
    client = HttpHospitalBackendClient("http://127.0.0.1:8000")
    out = await client._request("GET", "/health")
    assert attempts == 2
    assert out == {"ok": True}
