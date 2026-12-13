from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

SMALLEST_BASE_URL = "https://api.smallest.ai/waves/v1"
SMALLEST_TTS_WS_URL = "wss://api.smallest.ai/waves/v1/tts/live"
SMALLEST_STT_WS_URL = "wss://api.smallest.ai/waves/v1/stt/live"

SUPPORTED_SMALLEST_TTS_MODELS = ("lightning_v3.1_pro", "lightning_v3.1")
SUPPORTED_SMALLEST_STT_MODELS = ("pulse",)

_ROOT_DIR = Path(__file__).resolve().parent.parent


def _resolve_smallest_env(key: str, default: str = "") -> str:
    val = os.getenv(key, "").strip()
    if val:
        return val
    env_file = _ROOT_DIR / ".env"
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            s = raw.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            if k.strip() == key:
                return v.strip() or default
    return default


@dataclass(frozen=True)
class SmallestVoiceConfig:
    stt_model: str
    tts_model: str
    stt_language: str
    tts_language: str
    voice_id: str
    sample_rate_stt: int = 16000
    sample_rate_tts: int = 24000
    base_url: str = SMALLEST_BASE_URL
    ws_url: str = SMALLEST_TTS_WS_URL


def normalize_smallest_language(language: str | None) -> str:
    lang = (language or "en").strip().lower()
    if lang.startswith("te"):
        return "te"
    if "hinglish" in lang or "hindi-english" in lang:
        return "hinglish"
    if lang.startswith("hi"):
        return "hi"
    return "en"


def resolve_smallest_voice_config(language: str = "en") -> SmallestVoiceConfig:
    """
    Resolve verified Smallest AI Waves STT (Pulse) and TTS (Lightning) options
    per caller language. Defaults strictly follow official livekit-plugins-smallestai==1.9.2
    and docs.smallest.ai contracts:
    - TTS models: 'lightning_v3.1_pro' (default voice 'meher', accepts 'en'|'hi'|'auto'),
      or 'lightning_v3.1' (default voice 'sophia', accepts 'te' directly as well as 'en'|'hi').
    - STT model: 'pulse' streaming/batch ('multi' for hinglish/mixed code-switching).
    """
    key = normalize_smallest_language(language)
    tts_model = _resolve_smallest_env("SMALLEST_TTS_MODEL", "lightning_v3.1_pro")
    if tts_model not in SUPPORTED_SMALLEST_TTS_MODELS:
        raise ValueError(
            f"Unsupported SMALLEST_TTS_MODEL '{tts_model}'. Supported: {', '.join(SUPPORTED_SMALLEST_TTS_MODELS)}"
        )

    stt_model = _resolve_smallest_env("SMALLEST_STT_MODEL", "pulse")
    if stt_model not in SUPPORTED_SMALLEST_STT_MODELS:
        raise ValueError(
            f"Unsupported SMALLEST_STT_MODEL '{stt_model}'. Supported streaming model: {', '.join(SUPPORTED_SMALLEST_STT_MODELS)}"
        )

    default_voice = "meher" if tts_model == "lightning_v3.1_pro" else "sophia"
    voice_override = (
        _resolve_smallest_env(f"SMALLEST_VOICE_ID_{key.upper()}")
        or _resolve_smallest_env("SMALLEST_VOICE_ID")
        or default_voice
    )

    stt_lang_map = {
        "en": "en",
        "hinglish": "multi",
        "hi": "hi",
        "te": "te",
    }
    if tts_model == "lightning_v3.1_pro":
        # Official plugin docstring notes lightning_v3.1_pro supports 'en', 'hi', and 'auto'.
        tts_lang_map = {
            "en": "en",
            "hinglish": "auto",
            "hi": "hi",
            "te": "auto",
        }
    else:
        tts_lang_map = {
            "en": "en",
            "hinglish": "auto",
            "hi": "hi",
            "te": "te",
        }

    return SmallestVoiceConfig(
        stt_model=stt_model,
        tts_model=tts_model,
        stt_language=stt_lang_map[key],
        tts_language=tts_lang_map[key],
        voice_id=voice_override,
        base_url=_resolve_smallest_env("SMALLEST_BASE_URL", SMALLEST_BASE_URL).rstrip("/"),
        ws_url=_resolve_smallest_env("SMALLEST_WS_URL", SMALLEST_TTS_WS_URL),
    )


def build_smallest_stt_kwargs(language: str = "en") -> dict[str, Any]:
    cfg = resolve_smallest_voice_config(language)
    return {
        "model": cfg.stt_model,
        "language": cfg.stt_language,
        "sample_rate": cfg.sample_rate_stt,
        "encoding": "linear16",
        "word_timestamps": True,
        "vad_events": True,
        "endpointing": True,
        "base_url": cfg.base_url,
    }


def build_smallest_tts_kwargs(language: str = "en") -> dict[str, Any]:
    cfg = resolve_smallest_voice_config(language)
    return {
        "model": cfg.tts_model,
        "voice_id": cfg.voice_id,
        "language": cfg.tts_language,
        "sample_rate": cfg.sample_rate_tts,
        "speed": 1.0,
        "output_format": "pcm",
        "use_continuations": True,
        "base_url": cfg.base_url,
        "ws_url": cfg.ws_url,
    }


def resolve_smallest_tts_update_kwargs(language: str = "en") -> dict[str, str]:
    cfg = resolve_smallest_voice_config(language)
    return {
        "language": cfg.tts_language,
        "voice_id": cfg.voice_id,
    }


async def synthesize_speech_rest(
    text: str,
    *,
    language: str = "en",
    output_format: str = "wav",
    api_key: str | None = None,
) -> bytes:
    """
    Direct Waves HTTP synthesis (`POST https://api.smallest.ai/waves/v1/tts`).
    Uses bearer auth from SMALLEST_API_KEY and never logs API keys.
    """
    resolved_key = (api_key or _resolve_smallest_env("SMALLEST_API_KEY")).strip()
    if not resolved_key:
        raise RuntimeError("SMALLEST_API_KEY is not configured")

    cfg = resolve_smallest_voice_config(language)
    payload = {
        "text": text,
        "model": cfg.tts_model,
        "voice_id": cfg.voice_id,
        "sample_rate": cfg.sample_rate_tts,
        "speed": 1.0,
        "language": cfg.tts_language,
        "output_format": output_format,
    }
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.post(
            f"{cfg.base_url}/tts",
            headers={
                "Authorization": f"Bearer {resolved_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
    if resp.status_code != 200:
        raise RuntimeError(f"Smallest AI TTS failed with HTTP {resp.status_code}")
    return resp.content


async def transcribe_audio_rest(
    audio_bytes: bytes,
    *,
    language: str = "en",
    model: str = "pulse",
    api_key: str | None = None,
) -> dict[str, Any]:
    """
    Direct Waves HTTP batch transcription (`POST https://api.smallest.ai/waves/v1/stt/`).
    """
    resolved_key = (api_key or _resolve_smallest_env("SMALLEST_API_KEY")).strip()
    if not resolved_key:
        raise RuntimeError("SMALLEST_API_KEY is not configured")

    cfg = resolve_smallest_voice_config(language)
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            f"{cfg.base_url}/stt/",
            params={
                "model": model,
                "language": cfg.stt_language,
                "word_timestamps": "true",
            },
            headers={
                "Authorization": f"Bearer {resolved_key}",
                "Content-Type": "application/octet-stream",
            },
            content=audio_bytes,
        )
    if resp.status_code != 200:
        raise RuntimeError(f"Smallest AI STT failed with HTTP {resp.status_code}")
    return resp.json()


async def check_smallest_connectivity(*, api_key: str | None = None) -> dict[str, Any]:
    """Verify live Smallest AI Waves REST API auth & TTS synthesis latency."""
    resolved_key = (api_key or _resolve_smallest_env("SMALLEST_API_KEY")).strip()
    cfg = resolve_smallest_voice_config("en")
    if not resolved_key:
        return {
            "provider": "smallestai_waves",
            "configured": False,
            "ok": False,
            "model": cfg.tts_model,
            "base_url": cfg.base_url,
            "error": "SMALLEST_API_KEY is not configured in environment or .env",
        }

    t0 = time.perf_counter()
    try:
        audio = await synthesize_speech_rest(
            "Namaste, welcome to Demo Multi-Specialty Hospital.",
            language="en",
            output_format="wav",
            api_key=resolved_key,
        )
        return {
            "provider": "smallestai_waves",
            "configured": True,
            "ok": len(audio) > 0,
            "tts_model": cfg.tts_model,
            "stt_model": cfg.stt_model,
            "voice_id": cfg.voice_id,
            "audio_bytes": len(audio),
            "base_url": cfg.base_url,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
    except Exception as exc:
        return {
            "provider": "smallestai_waves",
            "configured": True,
            "ok": False,
            "tts_model": cfg.tts_model,
            "base_url": cfg.base_url,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "error": str(exc) if resolved_key not in str(exc) else type(exc).__name__,
        }
