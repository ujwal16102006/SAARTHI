from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class SarvamVoiceConfig:
    stt_model: str
    tts_model: str
    language_code: str
    speaker: str | None


# Verified against livekit-plugins-sarvam==1.9.2 BULBUL_V4_FLASH_SPEAKERS:
# v4-flash encodes the language family inside speaker names (_en_, _enhi_, _hi_, _te_).
DEFAULT_VOICE_BY_LANG: dict[str, tuple[str, str]] = {
    "en": ("en-IN", "simran_en_customer"),
    "hinglish": ("hi-IN", "shubh_enhi_ads"),
    "hi": ("hi-IN", "ishita_hi_devotional"),
    "te": ("te-IN", "pooja_te_conversation"),
}

GREETING_LINES_BY_LANG: dict[str, str] = {
    "en": "Namaste! Welcome to Demo Multi-Specialty Hospital. How may I help you today?",
    "hinglish": "Namaste! Demo Multi-Specialty Hospital mein aapka swagat hai. Aaj main aapki kya madad kar sakti hoon?",
    "hi": "नमस्ते! डेमो मल्टी-स्पेशलिटी हॉस्पिटल में आपका स्वागत है। आज मैं आपकी क्या सहायता कर सकती हूँ?",
    "te": "నమస్కారం! డెమో మల్టీ-స్పెషాలిటీ హాస్పిటల్‌కు స్వాగతం. ఈరోజు నేను మీకు ఎలా సహాయం చేయగలను?",
}

FILLER_LINES_BY_LANG: dict[str, str] = {
    "en": "One moment please, I am checking that for you.",
    "hinglish": "Ek second rukiye, main abhi check kar rahi hoon.",
    "hi": "कृपया एक क्षण रुकिए, मैं अभी जांच कर रही हूँ।",
    "te": "ఒక్క క్షణం ఉండండి, నేను ఇప్పుడే చూస్తున్నాను.",
}


def normalize_language_key(language: str | None) -> str:
    lang = (language or "en").strip().lower()
    if lang.startswith("te"):
        return "te"
    if "hinglish" in lang or "hindi-english" in lang:
        return "hinglish"
    if lang.startswith("hi"):
        return "hi"
    return "en"


def resolve_voice_config(language: str) -> SarvamVoiceConfig:
    key = normalize_language_key(language)
    bcp47, default_speaker = DEFAULT_VOICE_BY_LANG[key]
    env_speaker = os.getenv(f"TTS_SPEAKER_{key.upper()}", "").strip()
    tts_model = os.getenv("TTS_MODEL", "bulbul:v4-flash").strip() or "bulbul:v4-flash"
    speaker = env_speaker or default_speaker

    # Validate selected speaker against installed livekit-plugins-sarvam when available
    try:
        from livekit.plugins.sarvam.tts import validate_model_speaker_compatibility

        if not validate_model_speaker_compatibility(tts_model, speaker):
            speaker = default_speaker
    except Exception:
        pass

    return SarvamVoiceConfig(
        stt_model=os.getenv("STT_MODEL", "saaras:v4").strip() or "saaras:v4",
        tts_model=tts_model,
        language_code=bcp47,
        speaker=speaker,
    )


def resolve_tts_update_kwargs(language: str) -> dict[str, str]:
    voice = resolve_voice_config(language)
    kwargs: dict[str, str] = {
        "target_language_code": voice.language_code,
    }
    if voice.speaker:
        kwargs["speaker"] = voice.speaker
    return kwargs


def get_greeting_line(language: str) -> str:
    return GREETING_LINES_BY_LANG[normalize_language_key(language)]


def get_filler_line(language: str) -> str:
    return FILLER_LINES_BY_LANG[normalize_language_key(language)]
