from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.core.config import get_settings
from app.core.security import (
    SESSION_COOKIE_NAME,
    SESSION_MAX_AGE_SEC,
    authenticate_staff,
    create_session_token,
    home_route_for_role,
    permissions_for_role,
    require_authenticated_user,
)
from app.schemas.hospital import AuthUserOut, DemoAccountOut, DemoAccountsResponseOut, LoginRequest

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _use_secure_cookie(request: Request) -> bool:
    settings = get_settings()
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return bool(settings.is_production or request.url.scheme == "https" or forwarded_proto == "https")


@router.post("/login", response_model=AuthUserOut)
async def login(req: LoginRequest, request: Request, response: Response):
    auth_res = authenticate_staff(req.username.strip(), req.password)
    if auth_res is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    username, role = auth_res
    token = create_session_token(username, role=role)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=_use_secure_cookie(request),
        max_age=SESSION_MAX_AGE_SEC,
        path="/",
    )
    return AuthUserOut(
        username=username,
        role=role,
        redirect_to=home_route_for_role(role),
        permissions=permissions_for_role(role),
    )


@router.post("/logout")
async def logout(request: Request, response: Response):
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        samesite="lax",
        secure=_use_secure_cookie(request),
    )
    return {"ok": True}


@router.get("/demo-accounts", response_model=DemoAccountsResponseOut)
async def demo_accounts():
    """Return synthetic local demo credentials ONLY when local/demo mode is active."""
    settings = get_settings()
    if not settings.is_demo_login_enabled:
        return DemoAccountsResponseOut(demo_enabled=False, accounts=[])
    raw_accounts = [
        ("supervisor", "Supervisor", settings.CONSOLE_USER, settings.CONSOLE_PASSWORD, "/", "Live call telemetry, department queues, audit oversight & settings"),
        ("receptionist", "Receptionist", settings.RECEPTIONIST_USER, settings.RECEPTIONIST_PASSWORD, "/reception", "Patient registration, lookup verification & appointment scheduling"),
        ("nurse", "Nurse", settings.NURSE_USER, settings.NURSE_PASSWORD, "/nurse", "Red-flag alerts, escalation briefs, live call takeover & resolution"),
    ]
    accounts: list[DemoAccountOut] = []
    for role, title, user, secret, route, summary in raw_accounts:
        if user and secret and not secret.startswith("pbkdf2_sha256$"):
            accounts.append(
                DemoAccountOut(
                    role=role,
                    title=title,
                    username=user,
                    password=secret,
                    route=route,
                    summary=summary,
                )
            )
    return DemoAccountsResponseOut(demo_enabled=bool(accounts), accounts=accounts)


@router.get("/me", response_model=AuthUserOut)
async def me(user: dict = Depends(require_authenticated_user)):
    role = str(user.get("role", "supervisor"))
    return AuthUserOut(
        username=str(user["sub"]),
        role=role,
        redirect_to=home_route_for_role(role),
        permissions=permissions_for_role(role),
    )
