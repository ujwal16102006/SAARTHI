from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx

from agent.state_machine import CallSessionState

logger = logging.getLogger("saarthi.llm")
_ROOT_DIR = Path(__file__).resolve().parent.parent


def _read_dotenv_fallback(keys: tuple[str, ...]) -> dict[str, str]:
    """Read specified keys from os.environ first, falling back cleanly to root .env if unset in process."""
    out: dict[str, str] = {}
    env_file = _ROOT_DIR / ".env"
    file_vals: dict[str, str] = {}
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            s = raw.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            file_vals[k.strip()] = v.strip()
    for k in keys:
        out[k] = os.getenv(k, file_vals.get(k, "")).strip()
    return out


class RuleBasedMockLLMExtractor:
    """
    Deterministic fallback extractor when OPENAI_API_KEY / LLM_API_KEY are unconfigured
    or unreachable. Never invents clinical advice; strictly extracts structured fields.
    """

    async def analyze_turn(self, utterance: str, session: CallSessionState) -> dict[str, Any]:
        low = utterance.lower()
        out: dict[str, Any] = {
            "risk_label": "LOW",
            "risk_score": 0.1,
            "risk_unsure": False,
        }

        if any(ord(c) >= 0x0C00 and ord(c) <= 0x0C7F for c in utterance):
            out["language"] = "te"
        elif any(ord(c) >= 0x0900 and ord(c) <= 0x097F for c in utterance):
            out["language"] = "hi"
        elif any(w in low for w in ("mujhe", "chahiye", "hai", "mera", "kal", "haan", "dard")):
            out["language"] = "hinglish"

        if any(w in low for w in ("prescribe", "medicine", "diagnosis", "diagnose", "which tablet")):
            out["intent"] = "clinical_advice"
            return out

        if "mri" in low or "మార్చాలి" in utterance or "reschedule" in low:
            out["intent"] = "reschedule"
            if "mri" in low:
                out["department_code"] = "RAD"
                out["modality"] = "MRI"
        elif "report" in low or "billing" in low or "invoice" in low:
            out["intent"] = "report_status"
        elif "ortho" in low or "knee" in low:
            out["intent"] = session.intent or "book_opd"
            out["department_code"] = "ORTHO"
            out["modality"] = "OPD"
        elif "cardio" in low:
            out["intent"] = session.intent or "book_opd"
            out["department_code"] = "CARDIO"
            out["modality"] = "OPD"

        phone_match = re.search(r"(\+?91[\s-]?)?([6-9]\d{9})\b", utterance)
        if phone_match:
            out["caller_phone"] = f"+91{phone_match.group(2)}"

        dob_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", utterance)
        if dob_match:
            out["dob"] = dob_match.group(1)

        name_match = re.search(
            r"(?:my name is|name is|i am|naam)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z.]*)?)",
            utterance,
            re.I,
        )
        if name_match:
            out["patient_name"] = name_match.group(1).strip()

        # Ambiguous non-rule symptom escalation hook
        if any(w in low for w in ("very dizzy and sweating", "unsure if emergency", "fainting repeatedly")):
            out["risk_label"] = "HIGH"
            out["risk_score"] = 0.85
            out["risk_unsure"] = True
            out["risk_reason"] = "Ambiguous high-risk distress"

        return out


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


class OpenAICompatibleLLMExtractor:
    """
    OpenAI-compatible GPT adapter (default model: gpt-6-luna).
    Reads OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL (plus LLM_* aliases) dynamically
    and falls back safely to RuleBasedMockLLMExtractor when credentials are absent or unreachable.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ) -> None:
        self._explicit_base_url = base_url
        self._explicit_api_key = api_key
        self._explicit_model = model
        self.fallback = RuleBasedMockLLMExtractor()
        self.last_provider_used: str = "uninitialized"

    def _resolve_config(self) -> tuple[str, str, str]:
        env = _read_dotenv_fallback(
            ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "OPENAI_BASE_URL", "OPENAI_API_KEY", "OPENAI_MODEL")
        )
        api_key = self._explicit_api_key if self._explicit_api_key is not None else (env["LLM_API_KEY"] or env["OPENAI_API_KEY"])
        base_url = (
            self._explicit_base_url
            if self._explicit_base_url is not None
            else (env["LLM_BASE_URL"] or env["OPENAI_BASE_URL"] or "https://api.openai.com/v1")
        )
        model = (
            self._explicit_model
            if self._explicit_model is not None
            else (env["LLM_MODEL"] or env["OPENAI_MODEL"] or "gpt-6-luna")
        )
        return base_url.rstrip("/"), api_key, model

    @property
    def base_url(self) -> str:
        return self._resolve_config()[0]

    @property
    def api_key(self) -> str:
        return self._resolve_config()[1]

    @property
    def model(self) -> str:
        return self._resolve_config()[2]

    @property
    def is_configured(self) -> bool:
        base_url, api_key, model = self._resolve_config()
        return bool(base_url and api_key and model)

    async def analyze_turn(self, utterance: str, session: CallSessionState) -> dict[str, Any]:
        base_url, api_key, model = self._resolve_config()
        if not (base_url and api_key and model):
            self.last_provider_used = "mock_fallback"
            return await self.fallback.analyze_turn(utterance, session)

        prompt = (
            "You are Saarthi, the structured NLU extractor for Demo Multi-Specialty Hospital receptionist operations. "
            "Never diagnose conditions or prescribe/advise treatment. "
            "Extract valid JSON ONLY with keys: "
            "intent (book_opd|reschedule|registration|report_status|prep_question|clinical_advice|unknown_policy|unknown), "
            "department_code (CARDIO|ORTHO|RAD|GEN_MED|null), "
            "modality (OPD|MRI|null), "
            "language (en|hinglish|hi|te), "
            "caller_phone (string|null), patient_name (string|null), dob (YYYY-MM-DD|null), "
            "symptoms (string|null), risk_label (LOW|MEDIUM|HIGH), risk_score (float 0..1), "
            "risk_unsure (bool), risk_reason (string|null)."
        )
        context_hint = f"Current state={session.current_state.value}, verified={session.is_verified}, language={session.language}."

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                body: dict[str, Any] = {
                    "model": model,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": f"Context: {context_hint}\nCaller utterance: {utterance}"},
                    ],
                }
                # Older standard chat models accept temperature=0; gpt-6/reasoning tiers enforce default (1)
                if not model.lower().startswith(("gpt-6", "gpt-5", "o1", "o3", "o4")):
                    body["temperature"] = 0

                resp = await client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=body,
                )
                if resp.status_code == 400:
                    err_low = resp.text.lower()
                    if "temperature" in err_low:
                        body.pop("temperature", None)
                    if "response_format" in err_low:
                        body.pop("response_format", None)
                    resp = await client.post(
                        f"{base_url}/chat/completions",
                        headers={"Authorization": f"Bearer {api_key}"},
                        json=body,
                    )
            if resp.status_code == 200:
                content = resp.json()["choices"][0]["message"]["content"]
                parsed = json.loads(_strip_json_fences(content))
                if isinstance(parsed, dict):
                    self.last_provider_used = f"openai_compatible:{model}"
                    return parsed
            else:
                logger.warning("OpenAI-compatible chat request returned status=%s model=%s", resp.status_code, model)
        except Exception as exc:
            logger.warning("OpenAI-compatible chat request failed (%s); falling back locally", type(exc).__name__)

        self.last_provider_used = "mock_fallback"
        return await self.fallback.analyze_turn(utterance, session)


async def check_openai_chat_connectivity(
    *,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Direct live connectivity verification helper for OpenAI-compatible GPT endpoint."""
    extractor = OpenAICompatibleLLMExtractor(base_url=base_url, api_key=api_key, model=model)
    resolved_base, resolved_key, resolved_model = extractor._resolve_config()
    if not resolved_key:
        return {
            "provider": "openai_compatible_chat",
            "configured": False,
            "ok": False,
            "model": resolved_model,
            "base_url": resolved_base,
            "error": "OPENAI_API_KEY / LLM_API_KEY is not configured in environment or .env",
        }

    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            payload: dict[str, Any] = {
                "model": resolved_model,
                "max_completion_tokens": 32,
                "messages": [{"role": "user", "content": "Reply with valid JSON: {\"ok\": true}"}],
            }
            resp = await client.post(
                f"{resolved_base}/chat/completions",
                headers={"Authorization": f"Bearer {resolved_key}"},
                json=payload,
            )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if resp.status_code == 200:
            data = resp.json()
            return {
                "provider": "openai_compatible_chat",
                "configured": True,
                "ok": True,
                "http_status": resp.status_code,
                "model": data.get("model", resolved_model),
                "base_url": resolved_base,
                "latency_ms": elapsed_ms,
            }
        return {
            "provider": "openai_compatible_chat",
            "configured": True,
            "ok": False,
            "http_status": resp.status_code,
            "model": resolved_model,
            "base_url": resolved_base,
            "latency_ms": elapsed_ms,
            "error": f"HTTP {resp.status_code}",
        }
    except Exception as exc:
        return {
            "provider": "openai_compatible_chat",
            "configured": True,
            "ok": False,
            "model": resolved_model,
            "base_url": resolved_base,
            "error": type(exc).__name__,
        }
