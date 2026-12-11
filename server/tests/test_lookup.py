import os
import tempfile as _tempfile

# File DB, see test_conversations.py for why not "sqlite://".
os.environ.setdefault("TAP_DATABASE_URL", "sqlite:///" + _tempfile.mkdtemp(prefix="taptest-") + "/test.db")
os.environ["TAP_RATE_LIMIT_ENABLED"] = "false"

import pytest
from fastapi.testclient import TestClient

from core.db import Base, engine
from services.lookup import keywords, norm
from main import app


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as c:
        yield c


def signup(client, name):
    email = f"{name}@example.com"
    r = client.post("/auth/register", json={"email": email, "name": name, "password": "password123"})
    jwt = client.post("/auth/login", json={"email": email, "password": "password123"}).json()["access_token"]
    return {"id": r.json()["id"], "h": {"Authorization": f"Bearer {jwt}"}}


def publish(client, who, title, summary="x", **kw):
    r = client.post("/entries", json={"title": title, "summary": summary, **kw}, headers=who["h"])
    assert r.status_code == 201, r.text
    return r.json()["id"]


def ask(client, who, q, **params):
    r = client.get("/entries/lookup", params={"q": q, **params}, headers=who["h"])
    assert r.status_code == 200, r.text
    return r.json()


def ids(hits):
    return [h["entry"]["id"] for h in hits]


def test_keywords_drop_glue_and_normalise_plurals():
    assert keywords("Why does the sessions table exist?") == ["session", "table"]
    assert keywords("Neden bu tablo var?") == ["tablo"]
    assert keywords("what is this?") == []
    assert norm("sessions") == "session" and norm("policies") == "policy" and norm("class") == "class" and norm("boxes") == "box"
    assert keywords("refresh_token rotation") == ["refresh", "token", "rotation"]  # identifiers split on _


def test_a_natural_language_question_finds_the_entry(client):
    ali, veli = signup(client, "ali"), signup(client, "veli")
    e = publish(client, ali, "Sessions table design", "Stores refresh token families for reuse detection.", visibility="team", repo="api")
    publish(client, ali, "Unrelated CSS cleanup", "Moved colours to tokens.", visibility="team", repo="api")
    hits = ask(client, veli, "Why does the sessions table exist?", repo="api")
    assert ids(hits) == [e]
    assert hits[0]["matched"] == ["session", "table"] and hits[0]["score"] > 0


def test_one_shared_word_is_not_enough_and_questions_with_no_keywords_find_nothing(client):
    ali, veli = signup(client, "ali"), signup(client, "veli")
    publish(client, ali, "Table of contents component", "UI.", visibility="team")
    assert ask(client, veli, "why does the sessions table exist") == []   # only "table" matches, "session" does not
    assert ask(client, veli, "what is this?") == []                       # nothing left after stop words
    assert ids(ask(client, veli, "table")) != []                          # a single-keyword question may match on one word


def test_whole_words_only(client):
    ali, veli = signup(client, "ali"), signup(client, "veli")
    publish(client, ali, "Start of the migration", "Kicking off.", visibility="team")
    assert ask(client, veli, "art") == []


def test_titles_outrank_summaries(client):
    ali, veli = signup(client, "ali"), signup(client, "veli")
    weak = publish(client, ali, "Misc notes", "Mentions the cache layer and invalidation rules once.", visibility="team")
    strong = publish(client, ali, "Cache invalidation rules", "Why we purge on write.", visibility="team")
    assert ids(ask(client, veli, "how does cache invalidation work")) == [strong, weak]


def test_visibility_is_respected(client):
    ali, veli, deniz = signup(client, "ali"), signup(client, "veli"), signup(client, "deniz")
    private = publish(client, ali, "Billing webhook retries", "Private notes.", visibility="private")
    shared = publish(client, ali, "Billing webhook signatures", "For veli only.", visibility="shared")
    team = publish(client, ali, "Billing webhook idempotency", "Everyone.", visibility="team")
    client.put(f"/entries/{shared}/shares", json={"user_ids": [veli["id"]], "group_ids": []}, headers=ali["h"])
    q = "billing webhook"
    assert set(ids(ask(client, ali, q))) == {private, shared, team}   # the author sees their own
    assert set(ids(ask(client, veli, q))) == {shared, team}
    assert ids(ask(client, deniz, q)) == [team]                       # never the private or shared-with-others ones


def test_repo_filter_keeps_repo_less_entries_but_not_other_repos(client):
    ali, veli = signup(client, "ali"), signup(client, "veli")
    api = publish(client, ali, "Deploy pipeline overview", "x", visibility="team", repo="api")
    web = publish(client, ali, "Deploy pipeline overview web", "x", visibility="team", repo="web")
    none = publish(client, ali, "Deploy pipeline general", "x", visibility="team")
    assert set(ids(ask(client, veli, "deploy pipeline", repo="api"))) == {api, none}
    assert set(ids(ask(client, veli, "deploy pipeline"))) == {api, web, none}


def test_limit_auth_and_audit_without_the_question_text(client):
    ali, veli = signup(client, "ali"), signup(client, "veli")
    for i in range(4):
        publish(client, ali, f"Queue worker note {i}", "x", visibility="team")
    assert len(ask(client, veli, "queue worker", limit=2)) == 2
    assert client.get("/entries/lookup", params={"q": "queue worker"}).status_code == 401
    assert client.get("/entries/lookup", params={"q": ""}, headers=veli["h"]).status_code == 422
    ask(client, veli, "UNIQUE-QUESTION-TEXT queue worker")
    log = client.get("/audit/me", headers=veli["h"]).json()
    assert any(e["action"] == "entry.lookup" for e in log) and "UNIQUE-QUESTION-TEXT" not in str(log)
