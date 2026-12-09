"""OpenID Connect sign-in (authorization code + PKCE). Works with Google and any
provider that publishes /.well-known/openid-configuration (Okta, Keycloak, ...).

The network-touching helpers (discovery, exchange_code, signing_key) are separate
functions so tests can replace them; token verification itself always runs for real.
"""

import base64
import hashlib
import secrets
import threading
import time
from urllib.parse import urlencode

import httpx
import jwt
from jwt import PyJWKClient

from core.config import settings

GOOGLE = "https://accounts.google.com"
CODE_TTL = 60


class OIDCError(Exception):
    """`public` messages are safe to show the user; others are replaced by a generic one."""

    def __init__(self, reason: str, public: str | None = None):
        super().__init__(reason)
        self.reason = reason
        self.public = public


# Provider access

_discovery: dict = {}
_jwks: dict[str, PyJWKClient] = {}

def discovery() -> dict:
    if not _discovery:
        url = settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration"
        r = httpx.get(url, timeout=10)
        r.raise_for_status()
        _discovery.update(r.json())

    return _discovery

def redirect_uri() -> str:
    return settings.public_url.rstrip("/") + "/auth/oidc/callback"



def exchange_code(code: str, verifier: str) -> str:
    r = httpx.post(
        discovery()["token_endpoint"],
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri(),
            "client_id": settings.oidc_client_id,
            "client_secret": settings.oidc_client_secret,
            "code_verifier": verifier,
        },
        timeout=10,
    )
    r.raise_for_status()
    return r.json()["id_token"]

def signing_key(id_token: str):
    uri = discovery()["jwks_uri"]
    if uri not in _jwks:
        _jwks[uri] = PyJWKClient(uri)
    return _jwks[uri].get_signing_key_from_jwt(id_token).key


# flow

def new_flow() -> dict:
    return {
        "state": secrets.token_urlsafe(24),
        "nonce": secrets.token_urlsafe(24),
        "verifier": secrets.token_urlsafe(48),
    }


def authorization_url(flow: dict) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(flow["verifier"].encode()).digest()).rstrip(b"=").decode()
    params = {
        "response_type": "code",
        "client_id": settings.oidc_client_id,
        "redirect_uri": redirect_uri(),
        "scope": "openid email profile",
        "state": flow["state"],
        "nonce": flow["nonce"],
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if settings.oidc_issuer.rstrip("/") == GOOGLE and len(settings.allowed_domains) == 1:
        params["hd"] = settings.allowed_domains[0]  # UI hint only; enforced in check_identity
    return discovery()["authorization_endpoint"] + "?" + urlencode(params)


def verify_id_token(id_token: str, nonce: str) -> dict:
    try:
        claims = jwt.decode(
            id_token,
            signing_key(id_token),
            algorithms=["RS256", "ES256"],
            audience=settings.oidc_client_id,
            leeway=10,
            options={"require": ["exp", "iat", "sub"]},
        )
    except jwt.PyJWTError as e:
        raise OIDCError(f"invalid id_token: {e}") from e
    issuers = {settings.oidc_issuer.rstrip("/")}
    if settings.oidc_issuer.rstrip("/") == GOOGLE:
        issuers.add("accounts.google.com")
    if str(claims.get("iss", "")).rstrip("/") not in issuers:
        raise OIDCError("wrong issuer")
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise OIDCError("nonce mismatch")
    return claims


def check_identity(claims: dict) -> str:
    """Return the lowercased email if this identity may sign in, else raise."""
    email = str(claims.get("email", "")).lower()
    if not email or "@" not in email:
        raise OIDCError("no email")
    if claims.get("email_verified") is not True:
        raise OIDCError("email not verified", "Your account's email address is not verified.")
    domains = settings.allowed_domains
    if not domains:  # fail closed: Google would otherwise admit any Google account
        raise OIDCError("no allowed domains configured", "Sign-in is not configured yet. Ask your administrator.")
    domain = email.rsplit("@", 1)[1]
    denied = "Use your company account to sign in."
    if domain not in domains:
        raise OIDCError(f"domain not allowed: {domain}", denied)
    # For Google Workspace the hosted-domain claim must agree with the email domain.
    if settings.oidc_issuer.rstrip("/") == GOOGLE and domain != "gmail.com" and claims.get("hd") != domain:
        raise OIDCError(f"hd claim mismatch for {domain}", denied)
    return email


# --- one-time codes: hand the session to the panel without putting a token in the URL ---

_codes: dict[str, tuple[int, float]] = {}
_lock = threading.Lock()


def issue_code(user_id: int) -> str:
    code = secrets.token_urlsafe(32)
    with _lock:
        now = time.monotonic()
        for k in [k for k, (_, exp) in _codes.items() if exp < now]:
            del _codes[k]
        _codes[code] = (user_id, now + CODE_TTL)
    return code


def redeem_code(code: str) -> int | None:
    with _lock:
        entry = _codes.pop(code, None)
    return entry[0] if entry and entry[1] >= time.monotonic() else None
