"""Targeted backend regression tests for Phase 1-3 audit bug fixes."""

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.core.database import AsyncSessionFactory
from app.services.rag_service import (
    DEFAULT_MIN_SIMILARITY_BY_MODEL,
    default_min_similarity_for_model,
    ensure_approved_documents_indexed,
    query_approved_documents,
)


@pytest.mark.asyncio
async def test_protected_ops_routes_enforce_rbac_and_service_key(
    client: AsyncClient, clean_calls, isolated_offline_providers
):
    call_resp = await client.post("/api/v1/calls", json={"caller_phone": "+919800000412", "language": "en"})
    assert call_resp.status_code == 201
    call_id = call_resp.json()["id"]

    esc_resp = await client.post(
        "/api/v1/escalate",
        json={
            "call_id": call_id,
            "rule_id": "R-01",
            "matched_symptoms": "chest pain",
            "llm_risk_label": "HIGH",
            "llm_risk_score": 0.95,
            "handoff_summary": "RBAC guard test",
        },
    )
    assert esc_resp.status_code == 201
    esc_id = esc_resp.json()["id"]

    # Unauthenticated calls MUST return 401
    for method, url, payload in [
        ("GET", "/api/v1/calls", None),
        ("GET", "/api/v1/calls/metrics", None),
        ("GET", f"/api/v1/calls/{call_id}", None),
        ("GET", "/api/v1/escalate/active", None),
        ("POST", f"/api/v1/escalate/{esc_id}/takeover", None),
        (
            "POST",
            "/api/v1/notify/whatsapp",
            {
                "recipient_phone": "+919800000412",
                "template_type": "booking_confirmation",
                "message_body": "Test",
            },
        ),
        ("GET", "/api/v1/notify/logs", None),
        ("POST", "/api/v1/queue/checkin", {"department_code": "ORTHO", "estimated_wait_min": 10}),
    ]:
        res = await client.request(method, url, json=payload)
        assert res.status_code == 401, f"Expected 401 on {method} {url}, got {res.status_code}"

    # Wrong internal service key MUST return 401
    bad_svc = await client.get("/api/v1/calls", headers={"X-Saarthi-Service-Key": "wrong-key"})
    assert bad_svc.status_code == 401

    # Wrong staff roles MUST return 403
    login_rec = await client.post(
        "/api/v1/auth/login",
        json={"username": "receptionist", "password": "receptionist-demo-local"},
    )
    assert login_rec.status_code == 200
    assert (await client.get("/api/v1/escalate/active")).status_code == 403
    assert (await client.post(f"/api/v1/escalate/{esc_id}/takeover")).status_code == 403
    await client.post("/api/v1/auth/logout")

    login_nurse = await client.post(
        "/api/v1/auth/login",
        json={"username": "nurse", "password": "nurse-demo-local"},
    )
    assert login_nurse.status_code == 200
    assert (
        await client.post("/api/v1/queue/checkin", json={"department_code": "ORTHO", "estimated_wait_min": 10})
    ).status_code == 403
    await client.post("/api/v1/auth/logout")

    # Valid internal service key succeeds for agent communication
    svc_headers = {"X-Saarthi-Service-Key": get_settings().effective_service_key}
    assert (await client.get("/api/v1/calls", headers=svc_headers)).status_code == 200
    assert (await client.get("/api/v1/calls/metrics", headers=svc_headers)).status_code == 200
    assert (await client.get("/api/v1/escalate/active", headers=svc_headers)).status_code == 200
    assert (await client.get("/api/v1/notify/logs", headers=svc_headers)).status_code == 200


@pytest.mark.asyncio
async def test_dashboard_metrics_operational_snapshot(
    client: AsyncClient, clean_calls, isolated_offline_providers
):
    svc_headers = {"X-Saarthi-Service-Key": get_settings().effective_service_key}
    empty_ops = (await client.get("/api/v1/calls/metrics", headers=svc_headers)).json()
    assert empty_ops["total_interactions"] == 0
    assert empty_ops["active_calls_count"] == 0
    assert empty_ops["total_appointments"] >= 3
    assert len(empty_ops["department_queues"]) == 4
    assert {q["department_code"] for q in empty_ops["department_queues"]} == {"CARDIO", "ORTHO", "RAD", "GEN_MED"}
    assert isinstance(empty_ops["recent_appointments"], list)
    assert isinstance(empty_ops["recent_activity"], list)

    c_resp = await client.post("/api/v1/calls", json={"caller_phone": "+919800000412", "language": "en"})
    assert c_resp.status_code == 201
    call_id = c_resp.json()["id"]

    await client.post(
        "/api/v1/escalate",
        json={
            "call_id": call_id,
            "rule_id": "R-01",
            "matched_symptoms": "chest pain",
            "llm_risk_label": "HIGH",
            "llm_risk_score": 0.94,
            "handoff_summary": "Metrics live count check",
        },
    )

    live_ops = (await client.get("/api/v1/calls/metrics", headers=svc_headers)).json()
    assert live_ops["total_interactions"] == 1
    assert live_ops["active_calls_count"] == 1
    assert live_ops["escalations_today"] == 1
    assert live_ops["pending_nurse_alerts"] >= 1
    assert len(live_ops["recent_activity"]) >= 1


@pytest.mark.asyncio
async def test_twilio_error_capture_without_secret_leak(
    client: AsyncClient, monkeypatch, clean_calls
):
    real_async_client = httpx.AsyncClient

    class MockTwilio422Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, auth=None, data=None, **kwargs):
            return httpx.Response(
                422,
                json={
                    "code": 63016,
                    "message": "Failed freeform delivery to +919800000412 outside 24h window",
                },
            )

    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "AC_TEST_FAKE_SID")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "fake-auth-token-secret")
    monkeypatch.setenv("TWILIO_WHATSAPP_FROM", "whatsapp:+17372508034")
    get_settings.cache_clear()
    monkeypatch.setattr(httpx, "AsyncClient", MockTwilio422Client)

    notif_id = None
    try:
        svc_headers = {"X-Saarthi-Service-Key": get_settings().effective_service_key}
        res = await client.post(
            "/api/v1/notify/whatsapp",
            headers=svc_headers,
            json={
                "recipient_phone": "+919800000412",
                "template_type": "booking_confirmation",
                "message_body": "Appointment confirmed.",
                "consent_confirmed": True,
            },
        )
        assert res.status_code == 201
        body = res.json()
        notif_id = body["id"]
        assert body["delivery_status"] == "failed"
        assert body["provider_code"] == "63016"
        assert body["error_detail"] is not None
        assert "9800000412" not in body["error_detail"]
        assert "fake-auth-token-secret" not in str(body)

        logs = await client.get("/api/v1/notify/logs", headers=svc_headers)
        assert logs.status_code == 200
        matching = [item for item in logs.json() if item["id"] == notif_id]
        assert len(matching) == 1
        assert matching[0]["provider_code"] == "63016"
        assert matching[0]["delivery_status"] == "failed"
    finally:
        monkeypatch.setattr(httpx, "AsyncClient", real_async_client)
        monkeypatch.delenv("TWILIO_ACCOUNT_SID", raising=False)
        monkeypatch.delenv("TWILIO_AUTH_TOKEN", raising=False)
        monkeypatch.delenv("TWILIO_WHATSAPP_FROM", raising=False)
        get_settings.cache_clear()
        if notif_id:
            async with AsyncSessionFactory() as db:
                async with db.begin():
                    await db.execute(text("DELETE FROM notifications WHERE id = :nid"), {"nid": notif_id})


@pytest.mark.asyncio
async def test_rag_model_calibrated_thresholds(client: AsyncClient, monkeypatch, isolated_offline_providers):
    assert DEFAULT_MIN_SIMILARITY_BY_MODEL["local-multilingual-1536"] == pytest.approx(0.22)
    assert DEFAULT_MIN_SIMILARITY_BY_MODEL["text-embedding-3-small"] == pytest.approx(0.42)
    assert DEFAULT_MIN_SIMILARITY_BY_MODEL["text-embedding-ada-002"] == pytest.approx(0.82)

    openai_3small = Settings(
        _env_file=None,
        OPENAI_API_KEY="sk-mock-calib-only",
        EMBEDDING_PROVIDER="openai",
        EMBEDDING_MODEL="text-embedding-3-small",
    )
    local_cfg = Settings(_env_file=None, EMBEDDING_PROVIDER="local", EMBEDDING_DIMENSIONS=1536)

    assert default_min_similarity_for_model("text-embedding-3-small") == pytest.approx(0.42)
    assert default_min_similarity_for_model("text-embedding-ada-002") == pytest.approx(0.82)
    assert default_min_similarity_for_model("local-multilingual-1536") == pytest.approx(0.22)

    # Simulate realistic 3-small separation: Cardiology ~0.62, CEO home address ~0.30
    def _calibrated_vec(text_val: str) -> list[float]:
        low = text_val.lower()
        vec = [0.0] * 1536
        if "cardiology" in low:
            vec[0], vec[1] = 0.80, 0.60
        elif "ceo" in low or "home address" in low or "personal phone" in low:
            vec[0], vec[2] = 0.30, 0.9539
        else:
            vec[3] = 1.0
        return vec

    class MockCalibrationClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None, **kwargs):
            return httpx.Response(200, json={"data": [{"embedding": _calibrated_vec(json["input"])}]})

    real_async_client = httpx.AsyncClient
    monkeypatch.setenv("OPENAI_API_KEY", "sk-mock-calib-only")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "openai")
    monkeypatch.setenv("EMBEDDING_MODEL", "text-embedding-3-small")
    monkeypatch.setattr(httpx, "AsyncClient", MockCalibrationClient)

    try:
        async with AsyncSessionFactory() as db:
            # Force re-index cleanly even if prior live test already indexed under text-embedding-3-small
            await ensure_approved_documents_indexed(db, settings=local_cfg)
            await ensure_approved_documents_indexed(db, settings=openai_3small)
            pos = await query_approved_documents(
                db, query="Where is the Cardiology Department?", settings=openai_3small
            )
            assert pos.grounded is True
            assert pos.handoff_required is False
            assert pos.department_code == "CARDIO"
            assert pos.score >= 0.42

            neg = await query_approved_documents(
                db, query="What is the hospital CEO personal home address?", settings=openai_3small
            )
            assert neg.grounded is False
            assert neg.handoff_required is True
            assert neg.score < 0.42
    finally:
        monkeypatch.setattr(httpx, "AsyncClient", real_async_client)
        async with AsyncSessionFactory() as db:
            await ensure_approved_documents_indexed(db, settings=local_cfg)


@pytest.mark.asyncio
async def test_demo_accounts_endpoint_restricted_to_non_production(
    client: AsyncClient, monkeypatch
):
    from app.core.security import authenticate_staff, hash_password, verify_password

    hashed = hash_password("StrongDemoPass!99")
    assert hashed.startswith("pbkdf2_sha256$210000$")
    assert verify_password("StrongDemoPass!99", hashed) is True
    assert verify_password("WrongPass", hashed) is False

    # Hashed credentials configured in env also authenticate properly
    monkeypatch.setenv("NURSE_PASSWORD", hashed)
    get_settings.cache_clear()
    assert authenticate_staff("nurse", "StrongDemoPass!99") == ("nurse", "nurse")
    monkeypatch.delenv("NURSE_PASSWORD", raising=False)
    get_settings.cache_clear()
    # In local/development mode, returns the 3 synthetic demo roles and all 3 authenticate
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("ALLOW_DEMO_LOGIN", "true")
    get_settings.cache_clear()
    try:
        res = await client.get("/api/v1/auth/demo-accounts")
        assert res.status_code == 200
        body = res.json()
        assert body["demo_enabled"] is True
        roles = {a["role"]: a for a in body["accounts"]}
        assert set(roles.keys()) == {"supervisor", "receptionist", "nurse"}
        assert roles["supervisor"]["route"] == "/"
        assert roles["receptionist"]["route"] == "/reception"
        assert roles["nurse"]["route"] == "/nurse"

        for role, acct in roles.items():
            login_res = await client.post(
                "/api/v1/auth/login",
                json={"username": acct["username"], "password": acct["password"]},
            )
            assert login_res.status_code == 200
            assert login_res.json()["role"] == role
            assert login_res.json()["redirect_to"] == acct["route"]
            await client.post("/api/v1/auth/logout")

        # Disabled explicitly via ALLOW_DEMO_LOGIN=false
        monkeypatch.setenv("ALLOW_DEMO_LOGIN", "false")
        get_settings.cache_clear()
        off_res = await client.get("/api/v1/auth/demo-accounts")
        assert off_res.status_code == 200
        assert off_res.json() == {"demo_enabled": False, "accounts": []}

        # Automatically disabled in production even if ALLOW_DEMO_LOGIN is omitted/true
        monkeypatch.setenv("APP_ENV", "production")
        monkeypatch.setenv("ALLOW_DEMO_LOGIN", "true")
        get_settings.cache_clear()
        prod_res = await client.get("/api/v1/auth/demo-accounts")
        assert prod_res.status_code == 200
        assert prod_res.json() == {"demo_enabled": False, "accounts": []}
    finally:
        monkeypatch.delenv("APP_ENV", raising=False)
        monkeypatch.delenv("ALLOW_DEMO_LOGIN", raising=False)
        get_settings.cache_clear()
