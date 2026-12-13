from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import httpx
import redis.asyncio as aioredis

_ROOT_DIR = Path(__file__).resolve().parent.parent


def _resolve_internal_service_key() -> str:
    env_vals: dict[str, str] = {}
    env_file = _ROOT_DIR / ".env"
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            s = raw.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            env_vals[k.strip()] = v.strip()

    explicit = os.getenv("INTERNAL_SERVICE_KEY", env_vals.get("INTERNAL_SERVICE_KEY", "")).strip()
    if explicit:
        return explicit
    secret = os.getenv("SESSION_SECRET", env_vals.get("SESSION_SECRET", "local-dev-session-secret-change-in-prod")).strip()
    return hashlib.sha256(f"saarthi-internal:{secret}".encode("utf-8")).hexdigest()[:40]


class RedisStateStore:
    """Persists deterministic 12-state journey checkpoints in Redis so dropped calls resume cleanly."""

    def __init__(self, redis_url: str | None = None) -> None:
        self.redis_url = redis_url or os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
        self._client = aioredis.from_url(self.redis_url, encoding="utf-8", decode_responses=True)

    async def save_state(self, call_id: str, payload: dict[str, Any]) -> None:
        await self._client.set(f"saarthi:agent:session:{call_id}", json.dumps(payload, default=str), ex=86400)

    async def load_state(self, call_id: str) -> dict[str, Any] | None:
        raw = await self._client.get(f"saarthi:agent:session:{call_id}")
        return json.loads(raw) if raw else None

    async def close(self) -> None:
        await self._client.aclose()


class HttpHospitalBackendClient:
    """HTTP adapter calling FastAPI's 7 hospital APIs with retry-once timeout resilience."""

    def __init__(self, base_url: str | None = None, timeout_sec: float = 4.0) -> None:
        self.base_url = (base_url or os.getenv("API_BASE_URL", "http://127.0.0.1:8000")).rstrip("/")
        self.timeout_sec = timeout_sec
        self.service_key = _resolve_internal_service_key()

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        last_exc: Exception | None = None
        headers = dict(kwargs.pop("headers", {}) or {})
        headers.setdefault("X-Saarthi-Service-Key", self.service_key)
        async with httpx.AsyncClient(base_url=self.base_url, timeout=self.timeout_sec) as client:
            for attempt in range(2):  # Retry once on transient timeout or 5xx
                try:
                    resp = await client.request(method, path, headers=headers, **kwargs)
                    if resp.status_code >= 500 and attempt == 0:
                        continue
                    resp.raise_for_status()
                    return resp.json()
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    last_exc = exc
                    if attempt == 0:
                        continue
                    raise
        if last_exc:
            raise last_exc
        raise RuntimeError("Request failed")

    async def create_call(self, caller_phone: str, language: str) -> dict[str, Any]:
        return await self._request(
            "POST", "/api/v1/calls", json={"caller_phone": caller_phone, "language": language}
        )

    async def lookup_patient(
        self, *, phone: str | None = None, mrn: str | None = None, call_id: str | None = None
    ) -> dict[str, Any]:
        params: dict[str, str] = {}
        if phone:
            params["phone"] = phone
        if mrn:
            params["mrn"] = mrn
        if call_id:
            params["call_id"] = call_id
        return await self._request("GET", "/api/v1/patients/lookup", params=params)

    async def verify_patient(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/api/v1/patients/verify", json=payload)

    async def register_patient(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/api/v1/patients/register", json=payload)

    async def list_slots(self, *, department: str, modality: str | None = None) -> list[dict[str, Any]]:
        params: dict[str, str] = {"department": department, "only_available": "true"}
        if modality:
            params["modality"] = modality
        return await self._request("GET", "/api/v1/slots", params=params)

    async def confirm_booking(self, call_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", f"/api/v1/calls/{call_id}/confirm", json=payload)

    async def book_slot(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/api/v1/slots/book", json=payload)

    async def reschedule_slot(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/api/v1/slots/reschedule", json=payload)

    async def notify_whatsapp(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/api/v1/notify/whatsapp", json=payload)

    async def escalate(self, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._request("POST", "/api/v1/escalate", json=payload)

    async def get_call(self, call_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/api/v1/calls/{call_id}")

    async def process_agent_turn(
        self,
        *,
        call_id: str,
        utterance: str,
        language: str | None = None,
        latency_mode: str = "audio",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "call_id": call_id,
            "utterance": utterance,
            "latency_mode": latency_mode,
        }
        if language:
            payload["language"] = language
        return await self._request("POST", "/api/v1/agent/turn", json=payload)

    async def get_billing_reports(self, patient_id: str, call_id: str) -> dict[str, Any]:
        return await self._request(
            "GET", f"/api/v1/billing-reports/{patient_id}", params={"call_id": call_id}
        )
