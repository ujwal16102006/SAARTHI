from __future__ import annotations

import hashlib
import hmac
import os
from functools import lru_cache
from typing import Any, Callable

from fastapi import Cookie, Header, HTTPException, status
from itsdangerous import BadSignature, Serializer, SignatureExpired, URLSafeTimedSerializer, base64_encode

from app.core.config import get_settings

SESSION_COOKIE_NAME = "saarthi_session"
SESSION_MAX_AGE_SEC = 8 * 3600

ROLE_HOME_ROUTES: dict[str, str] = {
    "supervisor": "/",
    "receptionist": "/reception",
    "nurse": "/nurse",
    "triage_nurse": "/nurse",
}

ROLE_PERMISSIONS: dict[str, list[str]] = {
    "supervisor": [
        "view_console",
        "view_queues",
        "view_escalations",
        "takeover_call",
        "resolve_escalation",
        "manage_appointments",
        "register_patient",
        "view_audit",
        "view_rag",
        "manage_settings",
    ],
    "receptionist": [
        "view_queues",
        "view_patients",
        "register_patient",
        "view_appointments",
        "manage_appointments",
        "view_departments",
        "view_audit",
        "view_rag",
    ],
    "nurse": [
        "view_escalations",
        "takeover_call",
        "resolve_escalation",
        "view_patient_summary",
        "view_audit",
        "view_rag",
    ],
    "triage_nurse": [
        "view_escalations",
        "takeover_call",
        "resolve_escalation",
        "view_patient_summary",
        "view_audit",
        "view_rag",
    ],
}


class _UncompressedTimedSerializer(URLSafeTimedSerializer):
    """Emit uncompressed base64url JSON payloads so Edge WebCrypto verifies without zlib."""

    def dump_payload(self, obj: Any) -> bytes:
        return base64_encode(Serializer.dump_payload(self, obj))


def _serializer() -> URLSafeTimedSerializer:
    settings = get_settings()
    return _UncompressedTimedSerializer(settings.SESSION_SECRET, salt="saarthi-console-auth")


_PBKDF2_ITERATIONS = 210_000


def hash_password(plain: str, *, salt_hex: str | None = None) -> str:
    """Hash a staff password using PBKDF2-HMAC-SHA256 with a CSPRNG salt."""
    salt = bytes.fromhex(salt_hex) if salt_hex else os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", plain.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


@lru_cache(maxsize=16)
def _salted_hash_for_env_secret(stored_secret: str) -> str:
    return hash_password(stored_secret)


def verify_password(plain: str, stored_secret: str) -> bool:
    """Verify a plaintext password against either a pbkdf2_sha256$ hash or configured secret."""
    if not plain or not stored_secret:
        return False
    encoded_hash = (
        stored_secret
        if stored_secret.startswith("pbkdf2_sha256$")
        else _salted_hash_for_env_secret(stored_secret)
    )
    try:
        scheme, iter_str, salt_hex, expected_hex = encoded_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        derived = hashlib.pbkdf2_hmac(
            "sha256",
            plain.encode("utf-8"),
            bytes.fromhex(salt_hex),
            iterations,
        ).hex()
        return hmac.compare_digest(derived, expected_hex)
    except Exception:
        return False


def verify_console_credentials(username: str, password: str) -> bool:
    settings = get_settings()
    user_ok = hmac.compare_digest(username, settings.CONSOLE_USER)
    pass_ok = verify_password(password, settings.CONSOLE_PASSWORD)
    return user_ok and pass_ok


def authenticate_staff(username: str, password: str) -> tuple[str, str] | None:
    """Validate credentials against configured hospital staff accounts and return (username, role)."""
    settings = get_settings()
    accounts = [
        (settings.CONSOLE_USER, settings.CONSOLE_PASSWORD, "supervisor"),
        (settings.RECEPTIONIST_USER, settings.RECEPTIONIST_PASSWORD, "receptionist"),
        (settings.NURSE_USER, settings.NURSE_PASSWORD, "nurse"),
    ]
    for expected_user, expected_pass, role in accounts:
        if not expected_user or not expected_pass:
            continue
        user_ok = hmac.compare_digest(username, expected_user)
        pass_ok = verify_password(password, expected_pass)
        if user_ok and pass_ok:
            return expected_user, role
    return None


def home_route_for_role(role: str) -> str:
    return ROLE_HOME_ROUTES.get(role, "/")


def permissions_for_role(role: str) -> list[str]:
    return ROLE_PERMISSIONS.get(role, [])


def create_session_token(username: str, role: str = "supervisor") -> str:
    return _serializer().dumps({"sub": username, "role": role})


def decode_session_token(token: str) -> dict[str, Any]:
    try:
        data = _serializer().loads(token, max_age=SESSION_MAX_AGE_SEC)
    except (BadSignature, SignatureExpired) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        ) from exc
    if not isinstance(data, dict) or "sub" not in data:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session payload",
        )
    return data


async def require_authenticated_user(
    saarthi_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> dict[str, Any]:
    if not saarthi_session:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return decode_session_token(saarthi_session)


def require_roles(*allowed_roles: str) -> Callable[..., Any]:
    allowed = set(allowed_roles)

    async def _dependency(
        saarthi_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    ) -> dict[str, Any]:
        user = await require_authenticated_user(saarthi_session)
        role = str(user.get("role", ""))
        if role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions for role '{role}'",
            )
        return user

    return _dependency


require_supervisor = require_roles("supervisor")
require_reception_or_supervisor = require_roles("supervisor", "receptionist")
require_nurse_or_supervisor = require_roles("supervisor", "nurse", "triage_nurse")
require_staff = require_roles("supervisor", "receptionist", "nurse", "triage_nurse")


def require_staff_or_service(*allowed_roles: str) -> Callable[..., Any]:
    """
    Allow either an authenticated staff browser session (`saarthi_session` cookie with role
    in `allowed_roles`) OR internal voice worker authentication (`X-Saarthi-Service-Key`).
    """
    allowed = set(allowed_roles)

    async def _dependency(
        saarthi_session: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
        x_saarthi_service_key: str | None = Header(default=None, alias="X-Saarthi-Service-Key"),
    ) -> dict[str, Any]:
        settings = get_settings()
        if x_saarthi_service_key and hmac.compare_digest(
            x_saarthi_service_key.strip(), settings.effective_service_key
        ):
            return {"sub": "saarthi-voice-agent", "role": "service", "is_service": True}

        if not saarthi_session:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required",
            )
        user = decode_session_token(saarthi_session)
        role = str(user.get("role", ""))
        if allowed and role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions for role '{role}'",
            )
        return user

    return _dependency


require_any_staff_or_service = require_staff_or_service("supervisor", "receptionist", "nurse", "triage_nurse")
require_nurse_supervisor_or_service = require_staff_or_service("supervisor", "nurse", "triage_nurse")
require_reception_supervisor_or_service = require_staff_or_service("supervisor", "receptionist")
