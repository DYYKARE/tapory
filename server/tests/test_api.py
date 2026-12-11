import os
import tempfile as _tempfile

# A file database, not "sqlite://": an in-memory SQLite shares ONE connection across threads,
# and the long-poll / SSE endpoints read from a thread pool while other requests write. Concurrent
# use of a single sqlite3 connection segfaults. A file gives every thread its own connection.
os.environ.setdefault("TAP_DATABASE_URL", "sqlite:///" + _tempfile.mkdtemp(prefix="taptest-") + "/test.db")
os.environ["TAP_RATE_LIMIT_ENABLED"] = "false"

import pytest
from fastapi.testclient import TestClient

from core.config import settings
from core.db import Base, engine
from main import app


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(settings, "super_admin_emails", "ali@example.com,root@example.com")  # first test user is the admin
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


def signup(client, name):
    email = f"{name}@example.com"
    r = client.post("/auth/register", json={"email": email, "name": name, "password": "password123"})
    assert r.status_code == 201, r.text
    token = client.post("/auth/login", json={"email": email, "password": "password123"}).json()[
        "access_token"
    ]
    return {"id": r.json()["id"], "h": {"Authorization": f"Bearer {token}"}, "admin": r.json()["is_admin"]}


def publish(client, who, **kw):
    body = {"title": "t", "summary": "s", **kw}
    r = client.post("/entries", json=body, headers=who["h"])
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_placeholder_jwt_secret_is_refused_on_a_real_database(monkeypatch):
    from core.config import settings

    monkeypatch.setattr(settings, "jwt_secret", "change-me-openssl-rand-hex-32")
    monkeypatch.setattr(settings, "database_url", "postgresql+psycopg://u:p@db/x")
    with pytest.raises(RuntimeError, match="TAP_JWT_SECRET"), TestClient(app):
        pass


def test_auth_required(client):
    assert client.get("/entries").status_code == 401


def test_configured_super_admin_is_admin_and_login_fails_with_bad_password(client):
    ali = signup(client, "ali")
    assert ali["admin"] is True
    assert signup(client, "veli")["admin"] is False
    r = client.post("/auth/login", json={"email": "ali@example.com", "password": "wrong-password"})
    assert r.status_code == 401


def test_private_by_default(client):
    ali, veli = signup(client, "ali"), signup(client, "veli")
    eid = publish(client, ali)
    assert client.get(f"/entries/{eid}", headers=ali["h"]).status_code == 200
    assert client.get(f"/entries/{eid}", headers=veli["h"]).status_code == 404
    assert client.get("/entries", headers=veli["h"]).json() == []


def test_team_visibility(client):
    ali, veli = signup(client, "ali"), signup(client, "veli")
    eid = publish(client, ali, visibility="team")
    assert client.get(f"/entries/{eid}", headers=veli["h"]).status_code == 200


def test_shared_with_user_and_group(client):
    ali, veli, ayse = signup(client, "ali"), signup(client, "veli"), signup(client, "ayse")
    can = signup(client, "can")
    g = client.post("/groups", json={"name": "backend"}, headers=ali["h"]).json()
    assert (
        client.put(f"/groups/{g['id']}/members/{ayse['id']}", headers=ali["h"]).status_code == 204
    )
    eid = publish(
        client,
        ali,
        visibility="shared",
        shares={"user_ids": [veli["id"]], "group_ids": [g["id"]]},
    )
    for ok in (veli, ayse):
        assert client.get(f"/entries/{eid}", headers=ok["h"]).status_code == 200
    assert client.get(f"/entries/{eid}", headers=can["h"]).status_code == 404

    # revoke
    client.put(f"/entries/{eid}/shares", json={"user_ids": [], "group_ids": []}, headers=ali["h"])
    assert client.get(f"/entries/{eid}", headers=veli["h"]).status_code == 404


def test_only_author_changes_sharing_or_deletes(client):
    ali, veli = signup(client, "ali"), signup(client, "veli")
    eid = publish(client, ali, visibility="team")
    assert client.delete(f"/entries/{eid}", headers=veli["h"]).status_code == 403
    r = client.put(f"/entries/{eid}/shares", json={"user_ids": []}, headers=veli["h"])
    assert r.status_code == 403
    assert client.delete(f"/entries/{eid}", headers=ali["h"]).status_code == 204


def test_search_filters(client):
    ali = signup(client, "ali")
    publish(client, ali, title="Auth refactor", summary="moved to JWT", repo="api", tags=["auth"])
    publish(client, ali, title="CSS fix", summary="button color", repo="web", tags=["ui"])
    assert len(client.get("/entries", params={"q": "jwt"}, headers=ali["h"]).json()) == 1
    assert len(client.get("/entries", params={"repo": "web"}, headers=ali["h"]).json()) == 1
    assert len(client.get("/entries", params={"tag": "auth"}, headers=ali["h"]).json()) == 1


def test_secret_scan_blocks_publish(client):
    ali = signup(client, "ali")
    r = client.post(
        "/entries",
        json={"title": "t", "summary": "used key AKIAABCDEFGHIJKLMNOP here"},
        headers=ali["h"],
    )
    assert r.status_code == 422
    assert "AWS" in r.json()["detail"]


def test_users_picker_and_agents(client):
    ali, _ = signup(client, "ali"), signup(client, "veli")
    assert [u["name"] for u in client.get("/users", headers=ali["h"]).json()] == ["ali", "veli"]
    r = client.post("/agents", json={"name": "ali-laptop", "repos": ["api"]}, headers=ali["h"])
    assert r.status_code == 201 and r.json()["token"].startswith("tsha_")
    listed = client.get("/agents", headers=ali["h"]).json()
    assert len(listed) == 1 and "token" not in listed[0]


def test_agent_token_acts_as_owner_but_not_on_account_endpoints(client):
    ali = signup(client, "ali")
    token = client.post("/agents", json={"name": "a"}, headers=ali["h"]).json()["token"]
    ah = {"Authorization": f"Bearer {token}"}

    r = client.post("/entries", json={"title": "t", "summary": "s"}, headers=ah)
    assert r.status_code == 201
    eid = r.json()["id"]
    assert client.get(f"/entries/{eid}", headers=ali["h"]).status_code == 200  # authored as ali
    assert client.get("/users", headers=ah).status_code == 200

    assert client.get("/agents", headers=ah).status_code == 403
    assert client.post("/agents", json={"name": "x"}, headers=ah).status_code == 403
    assert client.delete(f"/entries/{eid}", headers=ah).status_code == 403
    assert client.get("/entries", headers={"Authorization": "Bearer tsha_bogus"}).status_code == 401


def test_change_visibility_and_group_members(client):
    ali, veli = signup(client, "ali"), signup(client, "veli")
    eid = publish(client, ali)  # private
    assert client.get(f"/entries/{eid}", headers=veli["h"]).status_code == 404

    r = client.patch(f"/entries/{eid}/visibility", json={"visibility": "team"}, headers=ali["h"])
    assert r.status_code == 200 and r.json()["visibility"] == "team"
    assert client.get(f"/entries/{eid}", headers=veli["h"]).status_code == 200

    # back to shared with nobody, then private again: veli loses access
    client.patch(f"/entries/{eid}/visibility", json={"visibility": "shared", "shares": {"user_ids": [veli["id"]]}}, headers=ali["h"])
    assert client.get(f"/entries/{eid}", headers=veli["h"]).status_code == 200
    client.patch(f"/entries/{eid}/visibility", json={"visibility": "private"}, headers=ali["h"])
    assert client.get(f"/entries/{eid}", headers=veli["h"]).status_code == 404
    assert client.get(f"/entries/{eid}/shares", headers=ali["h"]).json() == {"user_ids": [], "group_ids": []}

    # only the author may change it
    r = client.patch(f"/entries/{eid}/visibility", json={"visibility": "team"}, headers=veli["h"])
    assert r.status_code == 404  # not visible to veli, so not even a 403

    g = client.post("/groups", json={"name": "backend"}, headers=ali["h"]).json()
    client.put(f"/groups/{g['id']}/members/{veli['id']}", headers=ali["h"])
    members = client.get(f"/groups/{g['id']}/members", headers=veli["h"]).json()
    assert [m["name"] for m in members] == ["veli"]
