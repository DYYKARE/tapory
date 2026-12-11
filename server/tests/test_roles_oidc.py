import base64
import hashlib
import os
import time
from urllib.parse import parse_qs, urlparse

import tempfile as _tempfile

# A file database, not "sqlite://": an in-memory SQLite shares ONE connection across threads,
# and the long-poll / SSE endpoints read from a thread pool while other requests write. Concurrent
# use of a single sqlite3 connection segfaults. A file gives every thread its own connection.
os.environ.setdefault("TAP_DATABASE_URL", "sqlite:///" + _tempfile.mkdtemp(prefix="taptest-") + "/test.db")
os.environ["TAP_RATE_LIMIT_ENABLED"] = "false"

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from auth import oidc
from core.config import settings
from core.db import Base, SessionLocal, engine
from main import app
from core.migrate import ensure_schema
from models import AuditLog, User
from core.ratelimit import limiter
from auth.roles import sync_super_admins

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(settings, "super_admin_emails", "ali@example.com,root@example.com")  # first test user is the admin
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    limiter.clear()
    oidc._codes.clear()
    with TestClient(app) as c:
        yield c


def signup(client, name):
    email = f"{name}@example.com"
    r = client.post("/auth/register", json={"email": email, "name": name, "password": "password123"})
    assert r.status_code == 201, r.text
    tok = client.post("/auth/login", json={"email": email, "password": "password123"}).json()["access_token"]
    return {"id": r.json()["id"], "h": {"Authorization": f"Bearer {tok}"}, "role": r.json()["role"]}


def audit_actions(db=None):
    with SessionLocal() as db:
        return [(a.action, a.detail) for a in db.query(AuditLog).order_by(AuditLog.id)]


# ------------------------------------------------------------------ roles


def test_default_role_without_configured_super_admins(client, monkeypatch):
    monkeypatch.setattr(settings, "super_admin_emails", "")
    ali, veli = signup(client, "ali"), signup(client, "veli")
    assert (ali["role"], veli["role"]) == ("developer", "developer")  # nobody is promoted automatically
    me = client.get("/auth/me", headers=veli["h"]).json()
    assert me["role"] == "developer" and me["is_admin"] is False


def test_configured_super_admin_replaces_first_user_bootstrap(client, monkeypatch):
    monkeypatch.setattr(settings, "super_admin_emails", "boss@example.com")
    first = signup(client, "first")
    boss = signup(client, "boss")
    assert first["role"] == "developer"  # being first no longer matters
    assert boss["role"] == "super_admin"


def test_developers_cannot_use_admin_endpoints(client):
    signup(client, "root")
    dev = signup(client, "dev")
    assert client.get("/admin/users", headers=dev["h"]).status_code == 403
    assert client.post("/groups", json={"name": "x"}, headers=dev["h"]).status_code == 403
    assert client.get("/audit", headers=dev["h"]).status_code == 403


def test_only_super_admin_grants_admin_and_admins_cannot(client):
    root, a, b = signup(client, "root"), signup(client, "alice"), signup(client, "bob")

    # super admin promotes alice
    r = client.put(f"/admin/users/{a['id']}/role", json={"role": "admin"}, headers=root["h"])
    assert r.status_code == 200 and r.json()["role"] == "admin"

    # alice (admin) can do admin things...
    assert client.post("/groups", json={"name": "backend"}, headers=a["h"]).status_code == 201
    assert client.get("/audit", headers=a["h"]).status_code == 200
    users = client.get("/admin/users", headers=a["h"]).json()
    assert {u["email"] for u in users} >= {"root@example.com", "bob@example.com"}

    # ...but cannot hand out roles: not to bob, not to herself, not to anyone
    for target in (b["id"], a["id"], root["id"]):
        r = client.put(f"/admin/users/{target}/role", json={"role": "admin"}, headers=a["h"])
        assert r.status_code == 403
    assert client.get("/auth/me", headers=b["h"]).json()["role"] == "developer"

    # super admin can demote again
    r = client.put(f"/admin/users/{a['id']}/role", json={"role": "developer"}, headers=root["h"])
    assert r.json()["role"] == "developer"
    assert client.post("/groups", json={"name": "other"}, headers=a["h"]).status_code == 403


def test_super_admin_cannot_be_granted_or_changed_through_the_api(client):
    root, dev = signup(client, "root"), signup(client, "dev")
    assert client.put(f"/admin/users/{dev['id']}/role", json={"role": "super_admin"}, headers=root["h"]).status_code == 422
    assert client.put(f"/admin/users/{root['id']}/role", json={"role": "developer"}, headers=root["h"]).status_code == 403
    assert client.put("/admin/users/999/role", json={"role": "admin"}, headers=root["h"]).status_code == 404


def test_role_changes_are_audited_and_agent_tokens_are_refused(client):
    root, dev = signup(client, "root"), signup(client, "dev")
    client.put(f"/admin/users/{dev['id']}/role", json={"role": "admin"}, headers=root["h"])
    (ev,) = [d for a, d in audit_actions() if a == "user.role_change"]
    assert ev == {"from": "developer", "to": "admin"}

    token = client.post("/agents", json={"name": "a"}, headers=root["h"]).json()["token"]
    ah = {"Authorization": f"Bearer {token}"}
    assert client.get("/admin/users", headers=ah).status_code == 403
    assert client.put(f"/admin/users/{dev['id']}/role", json={"role": "developer"}, headers=ah).status_code == 403


def test_config_is_the_source_of_truth_for_super_admins(client, monkeypatch):
    signup(client, "root")  # super admin via config
    dev = signup(client, "dev")
    monkeypatch.setattr(settings, "super_admin_emails", "dev@example.com")
    with SessionLocal() as db:
        sync_super_admins(db)
        roles = {u.email: u.role for u in db.query(User)}
    assert roles == {"root@example.com": "admin", "dev@example.com": "super_admin"}
    assert dev["id"]


def test_old_schema_is_migrated_without_losing_users(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(255), name VARCHAR(120), "
                       "password_hash VARCHAR(255), is_admin BOOLEAN NOT NULL, created_at DATETIME)"))
        c.execute(text("INSERT INTO users (email, name, is_admin) VALUES ('a@x.com','A',1), ('b@x.com','B',0)"))
    ensure_schema(eng)
    ensure_schema(eng)  # idempotent
    with eng.connect() as c:
        assert dict(c.execute(text("SELECT email, role FROM users")).all()) == {"a@x.com": "developer", "b@x.com": "developer"}
        assert "is_admin" not in [r[1] for r in c.execute(text("PRAGMA table_info(users)"))]


# ------------------------------------------------------------------- OIDC


@pytest.fixture()
def sso(client, monkeypatch):
    monkeypatch.setattr(settings, "oidc_client_id", "client-id")
    monkeypatch.setattr(settings, "oidc_client_secret", "client-secret")
    monkeypatch.setattr(settings, "oidc_allowed_domains", "example.com")
    monkeypatch.setattr(settings, "super_admin_emails", "boss@example.com")
    box = {}
    monkeypatch.setattr(oidc, "discovery", lambda: {
        "authorization_endpoint": "https://idp.test/auth", "token_endpoint": "https://idp.test/token", "jwks_uri": "https://idp.test/jwks"})
    monkeypatch.setattr(oidc, "signing_key", lambda token: KEY.public_key())
    monkeypatch.setattr(oidc, "exchange_code", lambda code, verifier: box["id_token"])

    def login(key=KEY, state_override=None, drop_cookie=False, nonce_override=None, **claims):
        """Run the whole flow against the fake provider; returns the callback response."""
        r = client.get("/auth/oidc/login", follow_redirects=False)
        assert r.status_code == 303
        q = parse_qs(urlparse(r.headers["location"]).query)
        now = int(time.time())
        body = {"iss": "https://accounts.google.com", "aud": "client-id", "sub": "123", "iat": now, "exp": now + 300,
                "email": "dev@example.com", "email_verified": True, "hd": "example.com", "name": "Dev",
                "nonce": nonce_override or q["nonce"][0], **claims}
        body = {k: v for k, v in body.items() if v is not None}
        box["id_token"] = jwt.encode(body, key, algorithm="RS256")
        if drop_cookie:
            client.cookies.clear()
        return client.get("/auth/oidc/callback", params={"code": "c", "state": state_override or q["state"][0]},
                          follow_redirects=False), r

    return login


def finish(client, resp):
    loc = resp.headers["location"]
    assert loc.startswith("/#/auth?"), loc
    q = parse_qs(loc.split("?", 1)[1])
    return q


def test_google_sign_in_creates_a_developer(client, sso):
    resp, start = sso()
    q = finish(client, resp)
    assert "code" in q and "error" not in q
    assert "access_token" not in resp.headers["location"]  # no token in the URL

    tok = client.post("/auth/oidc/exchange", json={"code": q["code"][0]}).json()["access_token"]
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()
    assert (me["email"], me["name"], me["role"]) == ("dev@example.com", "Dev", "developer")
    assert ("auth.oidc_login", {"created": True}) in audit_actions()

    # PKCE: the challenge sent to the provider matches the verifier kept in the signed cookie
    verifier = jwt.decode(start.cookies["tap_oidc"], options={"verify_signature": False})["verifier"]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert parse_qs(urlparse(start.headers["location"]).query)["code_challenge"] == [challenge]


def test_the_code_is_single_use(client, sso):
    code = finish(client, sso()[0])["code"][0]
    assert client.post("/auth/oidc/exchange", json={"code": code}).status_code == 200
    assert client.post("/auth/oidc/exchange", json={"code": code}).status_code == 401
    assert client.post("/auth/oidc/exchange", json={"code": "made-up"}).status_code == 401


def test_super_admin_email_gets_super_admin_and_existing_accounts_are_linked(client, sso):
    q = finish(client, sso(email="boss@example.com", name="Boss")[0])
    tok = client.post("/auth/oidc/exchange", json={"code": q["code"][0]}).json()["access_token"]
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()["role"] == "super_admin"

    pw = signup(client, "dev")  # password account with the same email as a later SSO login
    client.put(f"/admin/users/{pw['id']}/role", json={"role": "admin"}, headers={"Authorization": f"Bearer {tok}"})
    q = finish(client, sso(email="dev@example.com")[0])
    tok2 = client.post("/auth/oidc/exchange", json={"code": q["code"][0]}).json()["access_token"]
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {tok2}"}).json()
    assert me["id"] == pw["id"] and me["role"] == "admin"  # same account, role kept
    assert ("auth.oidc_login", {"created": False}) in audit_actions()


def user_count():
    with SessionLocal() as db:
        return db.query(User).count()


@pytest.mark.parametrize("claims, message", [
    ({"email": "someone@gmail.com", "hd": None}, "company account"),            # personal Google account
    ({"email": "x@other.com", "hd": "other.com"}, "company account"),            # wrong domain
    ({"email": "x@example.com", "hd": "other.com"}, "company account"),          # hd disagrees with email domain
    ({"email": "x@example.com", "hd": None}, "company account"),                 # no hosted domain -> not Workspace
    ({"email_verified": False}, "not verified"),
])
def test_identities_outside_the_company_are_refused(client, sso, claims, message):
    before = user_count()
    q = finish(client, sso(**claims)[0])
    assert "code" not in q and message in q["error"][0]
    assert user_count() == before
    assert any(a == "auth.oidc_denied" for a, _ in audit_actions())


def test_denial_log_records_the_domain_not_the_address(client, sso):
    finish(client, sso(email="stranger@other.com", hd="other.com")[0])
    (d,) = [d for a, d in audit_actions() if a == "auth.oidc_denied"]
    assert d["domain"] == "other.com" and "stranger" not in str(audit_actions())


@pytest.mark.parametrize("kw", [
    {"key": OTHER_KEY},                       # signed by someone else
    {"aud": "someone-elses-client"},
    {"exp": 1, "iat": 0},                     # expired
    {"iss": "https://evil.example"},
    {"nonce_override": "replayed-nonce"},
])
def test_forged_or_replayed_tokens_are_refused(client, sso, kw):
    q = finish(client, sso(**kw)[0])
    assert "code" not in q and "Sign-in failed" in q["error"][0]
    assert user_count() == 0


def test_state_and_cookie_are_enforced(client, sso):
    assert "Sign-in failed" in finish(client, sso(state_override="attacker-state")[0])["error"][0]
    assert "Sign-in failed" in finish(client, sso(drop_cookie=True)[0])["error"][0]
    assert user_count() == 0


def test_no_allowed_domains_fails_closed(client, sso, monkeypatch):
    monkeypatch.setattr(settings, "oidc_allowed_domains", "")
    q = finish(client, sso()[0])
    assert "code" not in q and user_count() == 0


def test_sso_endpoints_404_when_not_configured(client):
    assert client.get("/auth/oidc/login", follow_redirects=False).status_code == 404
    assert client.get("/auth/config").json() == {"password": True, "oidc": None}


def test_password_sign_in_can_be_turned_off(client, sso, monkeypatch):
    signup(client, "ali")
    monkeypatch.setattr(settings, "password_auth", False)
    r = client.post("/auth/login", json={"email": "ali@example.com", "password": "password123"})
    assert r.status_code == 403 and "Google" in r.json()["detail"]
    assert client.post("/auth/register", json={"email": "n@example.com", "name": "n", "password": "password123"}).status_code == 403
    assert client.get("/auth/config").json() == {"password": False, "oidc": {"name": "Google"}}
