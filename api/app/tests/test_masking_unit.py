from __future__ import annotations

from app.core.masking import (
    mask_mrn,
    mask_phone,
    mask_pii_text,
    sanitize_error_payload,
    sanitize_tool_args,
)


def test_mask_phone_formats():
    assert mask_phone("+919800000412") == "+91 98•• ••• 412"
    assert mask_phone("9876543210") == "98•• ••• 210"
    assert mask_phone("") == ""


def test_mask_mrn_formats():
    assert mask_mrn("MRN-4471") == "••4471"
    assert mask_mrn("MRN-3108") == "••3108"


def test_mask_pii_text_scrubs_inline_secrets_phones_mrns_dobs():
    raw = "Call +919800000412 MRN-4471 DOB 1981-02-19 Bearer abc.def.ghi sk-proj-secret12345678 SMALLEST_API_KEY=sm_live_987654"
    masked = mask_pii_text(raw)
    assert "9800000412" not in masked
    assert "MRN-4471" not in masked
    assert "1981-02-19" not in masked
    assert "abc.def.ghi" not in masked
    assert "sk-proj-secret12345678" not in masked
    assert "sm_live_987654" not in masked
    assert "+91 98•• ••• 412" in masked
    assert "••4471" in masked


def test_sanitize_tool_args_and_errors():
    summary = sanitize_tool_args({"phone": "+919800000412", "mrn": "MRN-4471", "verification_token": "sec123"})
    assert "9800000412" not in summary
    assert "sec123" not in summary
    assert "+91 98•• ••• 412" in summary
    assert "••4471" in summary

    cleaned = sanitize_error_payload([{"loc": ["body", "phone"], "msg": "bad +919800000412", "input": "+919800000412"}])
    assert "input" not in cleaned[0]
    assert "9800000412" not in cleaned[0]["msg"]
