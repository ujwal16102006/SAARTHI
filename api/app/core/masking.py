from __future__ import annotations

import re
from typing import Any

# Match international or domestic phone numbers (10-13 digits with optional + and separators)
_PHONE_RE = re.compile(r"(?<!\d)(?:(?:\+|%2[Bb])?\d{1,3}[\s.-]?)?(?:\d[\s.-]?){9}\d(?!\d)")
_MRN_RE = re.compile(r"\b(MRN[-\s:]*)([A-Za-z0-9]{4,12})\b", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"\b(?:19\d{2}|20[01]\d|202[0-5])[-/](0[1-9]|1[0-2])[-/](0[1-9]|[12]\d|3[01])\b")
_DMY_DATE_RE = re.compile(r"\b(0[1-9]|[12]\d|3[01])[-/](0[1-9]|1[0-2])[-/](?:19\d{2}|20[01]\d|202[0-5])\b")
_TIMESTAMP_GUARD_RE = re.compile(r"\b20\d{2}-\d{2}-\d{2}\s+\d{2}:\d{2}(?::\d{2})?(?:\s*UTC)?\b")
_SECRET_RE = re.compile(
    r"(?i)(?:bearer\s+[A-Za-z0-9._-]+|\bsk-[A-Za-z0-9_-]{12,}|\b(?:openai_api_key|smallest_api_key|sarvam_api_key|llm_api_key|verification_token|password|api_key|token|secret)\s*[:=]\s*[^\s,;]+)"
)
_SENSITIVE_KEY_RE = re.compile(
    r"(phone|mobile|mrn|dob|birth|token|password|secret|auth|cookie|session|api_key|openai_api_key|smallest_api_key)",
    re.IGNORECASE,
)


def mask_phone(value: str | None) -> str:
    """Mask phone numbers while preserving country code/first 2 digits and last 3 digits."""
    if not value:
        return ""
    stripped = value.strip()
    digits = re.sub(r"\D", "", stripped)
    if len(digits) < 6:
        return "••••"
    if len(digits) >= 11 and (stripped.startswith("+") or (len(digits) == 12 and digits.startswith("91"))):
        cc_len = len(digits) - 10
        cc = digits[:cc_len]
        local = digits[cc_len:]
        return f"+{cc} {local[:2]}•• ••• {local[-3:]}"
    if len(digits) == 10:
        return f"{digits[:2]}•• ••• {digits[-3:]}"
    return f"{digits[:2]}•• ••• {digits[-3:]}"


def mask_mrn(value: str | None) -> str:
    """Mask MRN leaving only the trailing 4 characters (e.g. '••4471')."""
    if not value:
        return ""
    cleaned = re.sub(r"^MRN[-\s:]*", "", value.strip(), flags=re.IGNORECASE)
    if len(cleaned) <= 4:
        return f"••{cleaned}"
    return f"••{cleaned[-4:]}"


def mask_pii_text(text: str | None) -> str:
    """Scrub raw phones, MRNs, DOBs, and secret tokens from freeform text or logs."""
    if not text:
        return ""
    preserved: dict[str, str] = {}

    def _hold_ts(m: re.Match[str]) -> str:
        key = f"__TS_{len(preserved)}__"
        preserved[key] = m.group(0)
        return key

    out = _TIMESTAMP_GUARD_RE.sub(_hold_ts, text)
    out = _SECRET_RE.sub(
        lambda m: (
            m.group(0).split("=")[0].split(":")[0] + "=[REDACTED]"
            if ("=" in m.group(0) or ":" in m.group(0))
            else "Bearer [REDACTED]"
            if m.group(0).lower().startswith("bearer")
            else "[REDACTED_KEY]"
        ),
        out,
    )
    out = _MRN_RE.sub(lambda m: f"MRN {mask_mrn(m.group(2))}", out)
    out = _ISO_DATE_RE.sub("[REDACTED_DOB]", out)
    out = _DMY_DATE_RE.sub("[REDACTED_DOB]", out)
    out = _PHONE_RE.sub(lambda m: mask_phone(m.group(0)), out)
    for key, val in preserved.items():
        out = out.replace(key, val)
    return out


def sanitize_tool_args(args: dict[str, Any] | str | None) -> str:
    """Format and mask tool arguments before persistence or WebSocket broadcast."""
    if args is None:
        return ""
    if isinstance(args, str):
        return mask_pii_text(args)
    parts: list[str] = []
    for key, val in args.items():
        k_lower = key.lower()
        if val is None:
            continue
        if "phone" in k_lower or "mobile" in k_lower:
            safe_val = mask_phone(str(val))
        elif "mrn" in k_lower:
            safe_val = mask_mrn(str(val))
        elif _SENSITIVE_KEY_RE.search(k_lower):
            safe_val = "[REDACTED]"
        else:
            safe_val = mask_pii_text(str(val))
        parts.append(f"{key}={safe_val}")
    return ", ".join(parts)


def sanitize_error_payload(obj: Any) -> Any:
    """Strip Pydantic raw 'input' echoes and scrub PII from error payloads."""
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            if k == "input":
                continue
            cleaned[k] = sanitize_error_payload(v)
        return cleaned
    if isinstance(obj, list):
        return [sanitize_error_payload(item) for item in obj]
    if isinstance(obj, str):
        return mask_pii_text(obj)
    return obj
