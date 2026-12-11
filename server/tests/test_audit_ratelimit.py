import os
import tempfile as _tempfile

# A file database, not "sqlite://": an in-memory SQLite shares ONE connection across threads,
# and the long-poll / SSE endpoints read from a thread pool while other requests write. Concurrent
# use of a single sqlite3 connection segfaults. A file gives every thread its own connection.
os.environ.setdefault("TAP_DATABASE_URL", "sqlite:///" + _tempfile.mkdtemp(prefix="taptest-") + "/test.db")
os.environ["TAP_RATE_LIMIT_ENABLED"] = "false"  # individual tests switch it on

from datetime import UTC

import pytest
from fastapi.testclient import TestClient

from core.config import settings
from core.db import Base, engine
from core.ratelimit import limiter
from main import app


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(settings, "super_admin_emails", "ali@example.com,root@example.com")  # first test user is the admin
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    limiter.clear()
    with TestClient(app) as c:
        yield c
    limiter.clear()


@pytest.fixture()
def limits_on(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_enabled", True)


def signup(client, name):
    email = f"{name}@example.com"
    r = client.post("/auth/register", json={"email": email, "name": name, "password": "password123"})
    assert r.status_code == 201, r.text
    tok = client.post("/auth/login", json={"email": email, "password": "password123"}).json()["access_token"]
    return {"id": r.json()["id"], "h": {"Authorization": f"Bearer {tok}"}}


def events(client, who, **params):
    r = client.get("/audit", params=params, headers=who["h"])
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- audit


def test_publish_read_and_visibility_changes_are_logged(client):
    ali, veli = signup(client, "ali"), signup(client, "veli")  # ali is admin
    eid = client.post("/entries", json={"title": "t", "summary": "s", "visibility": "team"}, headers=ali["h"]).json()["id"]

    client.get(f"/entries/{eid}", headers=ali["h"])  # author reading own entry: not logged
    client.get(f"/entries/{eid}", headers=veli["h"])
    client.patch(f"/entries/{eid}/visibility", json={"visibility": "private"}, headers=ali["h"])

    ev = events(client, ali, target_type="entry", target_id=eid)
    assert [e["action"] for e in ev] == ["entry.visibility", "entry.read", "entry.publish"]
    assert ev[1]["actor"]["name"] == "veli"
    assert ev[0]["detail"] == {"from": "team", "to": "private", "users": 0, "groups": 0}


def test_search_logs_counts_but_never_the_query_text(client):
    ali = signup(client, "ali")
    client.post("/entries", json={"title": "t", "summary": "s"}, headers=ali["h"])
    client.get("/entries", params={"q": "my-secret-codename", "repo": "api"}, headers=ali["h"])
    (e,) = events(client, ali, action="entry.search")
    assert e["detail"] == {"results": 0, "has_query": True, "repo": "api", "tag": None, "author_id": None}
    assert "my-secret-codename" not in str(events(client, ali))


def test_failed_login_logs_email_only_for_real_accounts(client):
    ali = signup(client, "ali")
    client.post("/auth/login", json={"email": "ali@example.com", "password": "wrong-password"})
    client.post("/auth/login", json={"email": "hunter2hunter2@example.com", "password": "x" * 8})
    fails = events(client, ali, action="auth.login_failed")
    by_email = [f["detail"].get("email") for f in reversed(fails)]
    assert by_email == ["ali@example.com", None]


def test_blocked_secret_is_logged_without_the_secret(client):
    ali = signup(client, "ali")
    r = client.post("/entries", json={"title": "t", "summary": "AKIAABCDEFGHIJKLMNOP"}, headers=ali["h"])
    assert r.status_code == 422
    (e,) = events(client, ali, action="entry.secret_blocked")
    assert e["detail"] == {"kinds": ["AWS access key"]}
    assert "AKIA" not in str(events(client, ali))


def test_agent_actions_are_attributed_to_the_agent(client):
    ali = signup(client, "ali")
    agent = client.post("/agents", json={"name": "laptop"}, headers=ali["h"]).json()
    ah = {"Authorization": f"Bearer {agent['token']}"}
    client.post("/entries", json={"title": "t", "summary": "s"}, headers=ah)
    (e,) = events(client, ali, action="entry.publish")
    assert e["agent_id"] == agent["id"] and e["actor"]["name"] == "ali"
    assert client.get("/audit/me", headers=ah).status_code == 403  # agents can't read logs


def test_who_can_see_which_log(client):
    ali, veli = signup(client, "ali"), signup(client, "veli")
    eid = client.post("/entries", json={"title": "t", "summary": "s", "visibility": "team"}, headers=veli["h"]).json()["id"]
    client.get(f"/entries/{eid}", headers=ali["h"])

    assert client.get("/audit", headers=veli["h"]).status_code == 403  # not an admin
    assert client.get("/audit", headers={}).status_code == 401
    mine = client.get("/audit/me", headers=veli["h"]).json()
    assert {e["actor"]["name"] for e in mine} == {"veli"}  # only own actions

    # author sees who read the entry; a reader does not
    seen = client.get(f"/entries/{eid}/audit", headers=veli["h"]).json()
    assert "ali" in [e["actor"]["name"] for e in seen if e["action"] == "entry.read"]
    assert client.get(f"/entries/{eid}/audit", headers=ali["h"]).status_code == 403


# ----------------------------------------------------------- rate limits


def test_login_is_limited_per_ip(client, limits_on, monkeypatch):
    monkeypatch.setattr(settings, "login_per_minute", 3)
    monkeypatch.setattr(settings, "register_per_hour", 100)
    signup_codes = [
        client.post("/auth/login", json={"email": "a@example.com", "password": "password123"}).status_code
        for _ in range(4)
    ]
    assert signup_codes[:3] == [401, 401, 401] and signup_codes[3] == 429


def test_repeated_failures_lock_the_pair_even_for_the_right_password(client, limits_on):
    signup(client, "ali")
    bad = {"email": "ali@example.com", "password": "wrong-password"}
    assert [client.post("/auth/login", json=bad).status_code for _ in range(5)] == [401] * 5
    good = client.post("/auth/login", json={"email": "ali@example.com", "password": "password123"})
    assert good.status_code == 429 and int(good.headers["Retry-After"]) > 0
    # a different address is not locked out by someone else's failures
    other = client.post("/auth/login", json={"email": "bob@example.com", "password": "password123"})
    assert other.status_code == 401


def test_successful_login_clears_the_failure_count(client, limits_on):
    signup(client, "ali")
    bad = {"email": "ali@example.com", "password": "wrong-password"}
    for _ in range(4):
        client.post("/auth/login", json=bad)
    assert client.post("/auth/login", json={"email": "ali@example.com", "password": "password123"}).status_code == 200
    for _ in range(4):  # would have been the 5th-8th failure without the reset
        assert client.post("/auth/login", json=bad).status_code == 401


def test_register_is_limited_per_ip(client, limits_on, monkeypatch):
    monkeypatch.setattr(settings, "register_per_hour", 2)
    codes = [
        client.post("/auth/register", json={"email": f"u{i}@example.com", "name": "u", "password": "password123"}).status_code
        for i in range(3)
    ]
    assert codes == [201, 201, 429]


def test_api_limit_is_per_principal_and_agents_are_separate(client, limits_on, monkeypatch):
    monkeypatch.setattr(settings, "api_per_minute", 3)
    ali, veli = signup(client, "ali"), signup(client, "veli")
    agent = client.post("/agents", json={"name": "a"}, headers=ali["h"]).json()
    ah = {"Authorization": f"Bearer {agent['token']}"}
    # signup above already used some of the budget for each user, so measure from a clean slate
    limiter.clear()
    codes = [client.get("/users", headers=ali["h"]).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    assert client.get("/users", headers=veli["h"]).status_code == 200  # other user unaffected
    assert client.get("/users", headers=ah).status_code == 200  # ali's agent has its own budget


def test_publish_has_its_own_hourly_limit(client, limits_on, monkeypatch):
    monkeypatch.setattr(settings, "publish_per_hour", 2)
    ali = signup(client, "ali")
    codes = [client.post("/entries", json={"title": "t", "summary": "s"}, headers=ali["h"]).status_code for _ in range(3)]
    assert codes == [201, 201, 429]


def test_old_audit_rows_are_purged(client, monkeypatch):
    from datetime import datetime, timedelta

    from core.db import SessionLocal
    from models import AuditLog
    from services.audit import purge_old

    with SessionLocal() as db:
        old = datetime.now(UTC) - timedelta(days=settings.audit_retention_days + 1)
        db.add_all([AuditLog(action="old", ts=old), AuditLog(action="new")])
        db.commit()
        purge_old(db)
        assert [r.action for r in db.query(AuditLog)] == ["new"]
