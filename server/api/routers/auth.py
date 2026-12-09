import logging
import time
from urllib.parse import quote

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...auth import oidc
from ...services.audit import client_ip, record
from ...core.config import settings
from ...core.db import get_db
from ..deps import current_user
from ...models import User
from ...core.ratelimit import enforce, limiter, too_many
from ...auth.roles import SUPER_ADMIN, initial_role
from ...schemas import LoginIn, OIDCExchangeIn, RegisterIn, TokenOut, UserOut
from ...core.security import create_access_token, hash_password, verify_password

log = logging.getLogger("kb.auth")
router = APIRouter(prefix="/auth", tags=["auth"])

LOCKOUT_WINDOW = 15 * 60
FLOW_COOKIE = "kb_oidc"
FLOW_TTL = 600


def _require_password_auth() -> None:
    if not settings.password_auth:
        via = f" Sign in with {settings.oidc_name}." if settings.oidc_enabled else ""
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Password sign-in is disabled." + via)


@router.get("/config")
def auth_config():
    """What the sign-in screen should offer."""
    return {
        "password": settings.password_auth,
        "oidc": {"name": settings.oidc_name} if settings.oidc_enabled else None,
    }


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(request: Request, body: RegisterIn, db: Session = Depends(get_db)):
    _require_password_auth()
    enforce(f"register:{client_ip(request)}", settings.register_per_hour, 3600)
    user_count = db.scalar(select(func.count()).select_from(User))
    # The first account bootstraps the instance even if registration is closed.
    if not settings.allow_registration and user_count > 0:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Registration is closed")
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    user = User(
        email=email,
        name=body.name,
        password_hash=hash_password(body.password),
        role=initial_role(email, first_password_user=user_count == 0),
    )
    db.add(user)
    db.commit()
    record(db, request, user, "auth.register", "user", user.id)
    return user


@router.post("/login", response_model=TokenOut)
def login(request: Request, body: LoginIn, db: Session = Depends(get_db)):
    _require_password_auth()
    ip, email = client_ip(request), body.email.lower()
    enforce(f"login:{ip}", settings.login_per_minute, 60)

    # Lock out an (ip, email) pair after repeated failures. Keyed by IP as well, so a
    # stranger cannot lock a colleague out of their own account from elsewhere.
    fail_key = f"loginfail:{ip}:{email}"
    if settings.rate_limit_enabled and limiter.count(fail_key, LOCKOUT_WINDOW) >= settings.login_fail_max:
        raise too_many(LOCKOUT_WINDOW)

    user = db.scalar(select(User).where(User.email == email))
    if not user or not user.password_hash or not verify_password(body.password, user.password_hash):
        limiter.record(fail_key)
        # Only log the address if it belongs to an account: people mistype passwords into the email box.
        record(db, request, user, "auth.login_failed", detail={"email": email} if user else {})
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    limiter.reset(fail_key)
    record(db, request, user, "auth.login", "user", user.id)
    return TokenOut(access_token=create_access_token(user.id))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


# --- OpenID Connect ----------------------------------------------------------


def _back(error: str | None = None, code: str | None = None) -> RedirectResponse:
    target = "/#/auth?" + (f"error={quote(error)}" if error else f"code={quote(code or '')}")
    resp = RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)
    resp.delete_cookie(FLOW_COOKIE, path="/auth/oidc")
    return resp


@router.get("/oidc/login")
def oidc_login(request: Request):
    if not settings.oidc_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Single sign-on is not configured")
    enforce(f"login:{client_ip(request)}", settings.login_per_minute, 60)
    flow = oidc.new_flow()
    # Stateless: the flow secrets live in a short-lived signed cookie.
    cookie = jwt.encode(
        {**flow, "exp": int(time.time()) + FLOW_TTL}, settings.jwt_secret, algorithm="HS256"
    )
    resp = RedirectResponse(oidc.authorization_url(flow), status_code=status.HTTP_303_SEE_OTHER)
    resp.set_cookie(
        FLOW_COOKIE, cookie, max_age=FLOW_TTL, httponly=True, samesite="lax",
        secure=settings.public_url.startswith("https"), path="/auth/oidc",
    )
    return resp


@router.get("/oidc/callback")
def oidc_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
):
    if not settings.oidc_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Single sign-on is not configured")
    enforce(f"login:{client_ip(request)}", settings.login_per_minute, 60)

    def deny(reason: str, public: str | None = None, email: str | None = None):
        domain = email.rsplit("@", 1)[1] if email and "@" in email else None
        record(db, request, None, "auth.oidc_denied", detail={"reason": reason, "domain": domain})
        return _back(error=public or "Sign-in failed. Please try again.")

    if error or not code or not state:
        return deny(f"provider error: {error or 'missing code/state'}")
    try:
        flow = jwt.decode(request.cookies.get(FLOW_COOKIE, ""), settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return deny("missing or expired sign-in cookie")
    if state != flow["state"]:
        return deny("state mismatch")

    email = None
    try:
        claims = oidc.verify_id_token(oidc.exchange_code(code, flow["verifier"]), flow["nonce"])
        email = str(claims.get("email", "")).lower() or None
        email = oidc.check_identity(claims)
    except oidc.OIDCError as e:
        return deny(e.reason, e.public, email)
    except Exception as e:  # network/provider failure
        log.warning("OIDC sign-in failed: %s", e)
        return deny(f"provider request failed: {type(e).__name__}")

    user = db.scalar(select(User).where(User.email == email))
    created = user is None
    if created:
        user = User(email=email, name=claims.get("name") or email.split("@")[0], role=initial_role(email))
        db.add(user)
    elif email in settings.super_admins and user.role != SUPER_ADMIN:
        user.role = SUPER_ADMIN
    db.commit()
    record(db, request, user, "auth.oidc_login", "user", user.id, {"created": created})
    return _back(code=oidc.issue_code(user.id))


@router.post("/oidc/exchange", response_model=TokenOut)
def oidc_exchange(request: Request, body: OIDCExchangeIn):
    """The panel trades the one-time code from the redirect for a session token."""
    enforce(f"login:{client_ip(request)}", settings.login_per_minute, 60)
    user_id = oidc.redeem_code(body.code)
    if user_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign-in expired, please try again")
    return TokenOut(access_token=create_access_token(user_id))
