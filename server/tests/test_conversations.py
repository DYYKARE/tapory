import os
import tempfile as _tempfile
import threading
import time
from datetime import timedelta

# A file database, not "sqlite://": an in-memory SQLite shares ONE connection across threads,
# and the long-poll / SSE endpoints read from a thread pool while other requests write. Concurrent
# use of a single sqlite3 connection segfaults. A file gives every thread its own connection.
os.environ.setdefault("TAP_DATABASE_URL", "sqlite:///" + _tempfile.mkdtemp(prefix="taptest-") + "/test.db")
os.environ["TAP_RATE_LIMIT_ENABLED"] = "false"

import pytest
from fastapi.testclient import TestClient

from core.config import settings
from core.db import Base, SessionLocal, engine
from core.ratelimit import limiter
from main import app
from models import Grant, utcnow
from services.broker import broker, daemons, work


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(settings, "super_admin_emails", "ali@example.com,root@example.com")  # first test user is the admin
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    limiter.clear()
    daemons.clear()
    work.clear()
    with TestClient(app) as c:
        yield c


def signup(client, name):
    email = f"{name}@example.com"
    r = client.post("/auth/register", json={"email": email, "name": name, "password": "password123"})
    assert r.status_code == 201, r.text
    jwt = client.post("/auth/login", json={"email": email, "password": "password123"}).json()["access_token"]
    h = {"Authorization": f"Bearer {jwt}"}
    agent = client.post("/agents", json={"name": f"{name}-agent"}, headers=h).json()
    return {"id": r.json()["id"], "h": h, "ah": {"Authorization": f"Bearer {agent['token']}"}, "agent_id": agent["id"]}


@pytest.fixture()
def team(client):
    return signup(client, "root"), signup(client, "ece"), signup(client, "jamshid")  # root = admin


def share(client, owner, **kw):
    body = {"session_id": "sess-1", "session_title": "auth work", "repo": "api", "hours": 2, "max_questions": 10, **kw}
    r = client.post("/grants", json=body, headers=owner["h"])
    assert r.status_code == 201, r.text
    return r.json()


def start(client, asker, target, q="Why does the sessions table exist?", repo="api", **kw):
    return client.post("/conversations", json={"target_id": target["id"], "repo": repo, "question": q, **kw}, headers=asker["ah"])


def draft(client, target, cid, in_reply_to, content="Because of X.", **kw):
    return client.post(f"/conversations/{cid}/drafts", json={"in_reply_to": in_reply_to, "content": content, **kw}, headers=target["ah"])


def roles(detail):
    return [(m["role"], m["status"]) for m in detail["messages"]]


# ---------------------------------------------------------------- grants


def test_only_humans_manage_grants_and_askers_never_see_the_session(client, team):
    _, ece, jam = team
    body = {"session_id": "sess-1", "repo": "api"}
    assert client.post("/grants", json=body, headers=ece["ah"]).status_code == 403  # an agent cannot grant access
    g = share(client, ece)
    assert g["session_id"] == "sess-1"

    seen = client.get("/grants/received", headers=jam["ah"]).json()
    assert [r["owner"]["name"] for r in seen] == ["ece"]
    assert "session_id" not in seen[0] and "sess" not in str(seen)
    assert client.get("/grants/received", headers=ece["ah"]).json() == []  # own grants are not "received"

    assert client.delete(f"/grants/{g['id']}", headers=jam["h"]).status_code == 404  # not yours
    assert client.delete(f"/grants/{g['id']}", headers=ece["ah"]).status_code == 403
    assert client.delete(f"/grants/{g['id']}", headers=ece["h"]).status_code == 204
    assert client.get("/grants/received", headers=jam["ah"]).json() == []


def test_hours_are_capped(client, team):
    _, ece, _ = team
    g = share(client, ece, hours=999)
    with SessionLocal() as db:
        row = db.get(Grant, g["id"])
        assert (row.expires_at.replace(tzinfo=None) - utcnow().replace(tzinfo=None)) <= timedelta(hours=settings.grant_max_hours, minutes=1)


def test_no_grant_no_conversation(client, team):
    _, ece, jam = team
    r = start(client, jam, ece)
    assert r.status_code == 403 and "hasn't shared" in r.json()["detail"]


def test_grants_are_scoped_to_grantee_and_repo(client, team):
    root, ece, jam = team
    share(client, ece, grantee_id=root["id"], repo="api")
    assert start(client, jam, ece).status_code == 403                    # someone else's grant
    assert start(client, root, ece, repo="web").status_code == 403       # other repo
    assert start(client, root, ece, repo="api").status_code == 201
    share(client, ece, grantee_id=None, repo=None)                        # now: any teammate, any repo
    assert start(client, jam, ece, repo="anything").status_code == 201


def test_expired_revoked_and_exhausted_grants_stop_new_questions(client, team):
    _, ece, jam = team
    g = share(client, ece, max_questions=1)
    cid = start(client, jam, ece).json()["id"]  # uses the single question
    r = client.post(f"/conversations/{cid}/questions", json={"content": "and more?"}, headers=jam["ah"])
    assert r.status_code == 403 and "ended" in r.json()["detail"]
    assert start(client, jam, ece).status_code == 403  # exhausted: no new conversation either

    g2 = share(client, ece)
    with SessionLocal() as db:
        db.get(Grant, g2["id"]).expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    assert start(client, jam, ece).status_code == 403 and g["id"] != g2["id"]


# ----------------------------------------------------- the approval gate


def test_drafts_stay_hidden_until_a_human_approves(client, team):
    _, ece, jam = team
    share(client, ece)
    detail = start(client, jam, ece).json()
    cid, qid = detail["id"], detail["messages"][0]["id"]
    assert detail["my_role"] == "asker" and detail["messages"][0]["role"] == "question"

    # Ece's daemon sees the question, her agent drafts an answer
    (p,) = client.get("/daemon/pending", headers=ece["ah"]).json()
    assert (p["conversation_id"], p["message_id"], p["session_id"], p["asker"]["name"]) == (cid, qid, "sess-1", "jamshid")
    r = draft(client, ece, cid, qid, "It stores the refresh token families.", sources=["session sess-1"])
    assert r.status_code == 201
    assert client.get("/daemon/pending", headers=ece["ah"]).json() == []  # drafted: nothing left for the daemon

    # Jamshid's agent sees only its question: no draft, no hint of one
    seen = client.get(f"/conversations/{cid}", headers=jam["ah"]).json()
    assert roles(seen) == [("question", "delivered")]
    assert "refresh token families" not in str(seen)
    assert client.get(f"/conversations/{cid}/wait?after_seq=1&timeout=0", headers=jam["ah"]).json()["messages"] == []

    # Ece sees the draft awaiting approval
    mine = client.get(f"/conversations/{cid}", headers=ece["h"]).json()
    assert roles(mine) == [("question", "delivered"), ("answer", "pending_approval")]
    assert mine["pending_approvals"] == 1
    aid = mine["messages"][1]["id"]

    # An agent token can never approve its own draft; neither can the asker; a human target can
    assert client.post(f"/conversations/{cid}/messages/{aid}/approve", json={}, headers=ece["ah"]).status_code == 403
    assert client.post(f"/conversations/{cid}/messages/{aid}/approve", json={}, headers=jam["h"]).status_code == 403
    ok = client.post(f"/conversations/{cid}/messages/{aid}/approve", json={}, headers=ece["h"])
    assert ok.status_code == 200 and ok.json()["pending_approvals"] == 0

    seen = client.get(f"/conversations/{cid}", headers=jam["ah"]).json()
    assert roles(seen) == [("question", "delivered"), ("answer", "delivered")]
    ans = seen["messages"][1]
    assert ans["content"] == "It stores the refresh token families." and ans["answered_by"]["name"] == "ece"
    assert ans["edited"] is False


def test_a_human_can_edit_before_sending_and_the_asker_is_told(client, team):
    _, ece, jam = team
    share(client, ece)
    d = start(client, jam, ece).json()
    cid, qid = d["id"], d["messages"][0]["id"]
    aid = draft(client, ece, cid, qid, "Probably legacy.").json()["messages"][1]["id"]
    r = client.post(f"/conversations/{cid}/messages/{aid}/approve", json={"content": "Legacy from the 2023 migration."}, headers=ece["h"])
    m = r.json()["messages"][1]
    assert m["content"] == "Legacy from the 2023 migration." and m["edited"] is True
    assert client.get(f"/conversations/{cid}", headers=jam["ah"]).json()["messages"][1]["edited"] is True


def test_secrets_in_drafts_are_flagged_and_cannot_be_sent(client, team):
    _, ece, jam = team
    share(client, ece)
    d = start(client, jam, ece).json()
    cid, qid = d["id"], d["messages"][0]["id"]
    drafted = draft(client, ece, cid, qid, "Use key AKIAABCDEFGHIJKLMNOP to connect.").json()
    mine = client.get(f"/conversations/{cid}", headers=ece["h"]).json()["messages"][1]
    assert mine["warnings"] == ["AWS access key"]
    aid = drafted["messages"][1]["id"]
    assert client.get(f"/conversations/{cid}", headers=jam["ah"]).json()["messages"][0]["role"] == "question"  # never leaked

    r = client.post(f"/conversations/{cid}/messages/{aid}/approve", json={}, headers=ece["h"])
    assert r.status_code == 422  # blocked even though a human clicked approve
    fixed = client.post(f"/conversations/{cid}/messages/{aid}/approve", json={"content": "Use the shared credentials from the vault."}, headers=ece["h"])
    assert fixed.status_code == 200


def test_rejecting_tells_the_asker_but_not_what_the_draft_said(client, team):
    _, ece, jam = team
    share(client, ece)
    d = start(client, jam, ece).json()
    cid, qid = d["id"], d["messages"][0]["id"]
    aid = draft(client, ece, cid, qid, "SECRET-ISH DRAFT TEXT").json()["messages"][1]["id"]
    r = client.post(f"/conversations/{cid}/messages/{aid}/reject", json={"reason": "not mine to share"}, headers=ece["h"])
    assert r.status_code == 200
    seen = client.get(f"/conversations/{cid}", headers=jam["ah"]).json()
    assert roles(seen) == [("question", "delivered"), ("system", "delivered")]
    assert "chose not to answer" in seen["messages"][1]["content"] and "not mine to share" in seen["messages"][1]["content"]
    assert "SECRET-ISH" not in str(seen)
    assert client.get("/daemon/pending", headers=ece["ah"]).json() == []  # handled: don't redraft
    # a decided draft cannot be decided again
    assert client.post(f"/conversations/{cid}/messages/{aid}/approve", json={}, headers=ece["h"]).status_code == 409


# ------------------------------------------------------ several questions


def test_several_questions_in_one_conversation(client, team):
    _, ece, jam = team
    share(client, ece)
    d = start(client, jam, ece, q="Why does the sessions table exist?").json()
    cid, q1 = d["id"], d["messages"][0]["id"]
    a1 = draft(client, ece, cid, q1, "Refresh token families.").json()["messages"][1]["id"]
    client.post(f"/conversations/{cid}/messages/{a1}/approve", json={}, headers=ece["h"])

    # two follow-ups queued before anyone answers
    r = client.post(f"/conversations/{cid}/questions", json={"content": "Explain it like I'm five."}, headers=jam["ah"])
    assert r.status_code == 201
    r = client.post(f"/conversations/{cid}/questions", json={"content": "What happens on reuse?"}, headers=jam["ah"])
    q2, q3 = r.json()["messages"][2]["id"], r.json()["messages"][3]["id"]

    pend = client.get("/daemon/pending", headers=ece["ah"]).json()
    assert [p["message_id"] for p in pend] == [q2, q3]
    assert [h["role"] for h in pend[0]["history"]] == ["question", "answer"]  # earlier Q&A travels with the question
    assert "Refresh token families." in pend[0]["history"][1]["content"]

    assert draft(client, ece, cid, q1, "again").status_code == 409  # already answered
    assert draft(client, ece, cid, 9999, "x").status_code == 409
    assert draft(client, jam, cid, q2, "I answer myself").status_code == 403  # the asker cannot answer
    assert draft(client, ece, cid, q2, "Like a hotel key card.").status_code == 201
    assert [p["message_id"] for p in client.get("/daemon/pending", headers=ece["ah"]).json()] == [q3]

    # Only the asker may ask; the target cannot post questions into their own thread
    assert client.post(f"/conversations/{cid}/questions", json={"content": "hm"}, headers=ece["ah"]).status_code == 403


def test_only_participants_can_see_a_conversation(client, team):
    root, ece, jam = team
    share(client, ece)
    cid = start(client, jam, ece).json()["id"]
    assert client.get(f"/conversations/{cid}", headers=root["h"]).status_code == 404  # even an admin
    assert client.get(f"/conversations/{cid}", headers=root["ah"]).status_code == 404
    assert client.get("/conversations", headers=root["h"]).json() == []
    assert [c["id"] for c in client.get("/conversations", headers=jam["h"]).json()] == [cid]
    assert client.post(f"/conversations/{cid}/questions", json={"content": "x"}, headers=root["ah"]).status_code == 404


def test_closing_stops_everything(client, team):
    _, ece, jam = team
    share(client, ece)
    d = start(client, jam, ece).json()
    cid, qid = d["id"], d["messages"][0]["id"]
    assert client.post(f"/conversations/{cid}/close", headers=jam["ah"]).status_code == 403  # agents don't close
    assert client.post(f"/conversations/{cid}/close", headers=jam["h"]).json()["status"] == "closed"
    assert client.post(f"/conversations/{cid}/questions", json={"content": "more"}, headers=jam["ah"]).status_code == 409
    assert draft(client, ece, cid, qid).status_code == 409
    assert client.get("/daemon/pending", headers=ece["ah"]).json() == []


def test_revoking_the_grant_withdraws_open_questions_from_the_daemon(client, team):
    _, ece, jam = team
    g = share(client, ece)
    start(client, jam, ece)
    assert len(client.get("/daemon/pending", headers=ece["ah"]).json()) == 1
    client.delete(f"/grants/{g['id']}", headers=ece["h"])
    assert client.get("/daemon/pending", headers=ece["ah"]).json() == []


def _open_with_draft(client, ece, jam):
    g = share(client, ece)
    d = start(client, jam, ece, q="Why does the sessions table exist?").json()
    cid, qid = d["id"], d["messages"][0]["id"]
    return g, cid, qid


def test_draft_and_working_after_revoke_are_refused(client, team):
    _, ece, jam = team
    g, cid, qid = _open_with_draft(client, ece, jam)
    client.delete(f"/grants/{g['id']}", headers=ece["h"])
    assert draft(client, ece, cid, qid, "late").status_code == 409
    assert client.put(f"/conversations/{cid}/working/{qid}", headers=ece["ah"]).status_code in (409,)


def test_revoke_withdraws_pending_draft_and_asker_learns_only_that_access_ended(client, team):
    _, ece, jam = team
    g, cid, qid = _open_with_draft(client, ece, jam)
    aid = draft(client, ece, cid, qid, "SECRET-DRAFT-TEXT").json()["messages"][1]["id"]
    client.delete(f"/grants/{g['id']}", headers=ece["h"])
    r = client.post(f"/conversations/{cid}/messages/{aid}/approve", json={}, headers=ece["h"])
    assert r.status_code == 409
    mine = client.get("/conversations", headers=ece["h"]).json()
    assert mine[0]["pending_approvals"] == 0
    owner_view = client.get(f"/conversations/{cid}", headers=ece["h"]).json()
    assert [m["status"] for m in owner_view["messages"] if m["id"] == aid] == ["withdrawn"]
    asker_view = client.get(f"/conversations/{cid}", headers=jam["h"]).json()
    assert "SECRET-DRAFT-TEXT" not in str(asker_view) and "draft" not in str(asker_view["messages"]).lower()
    assert [m["role"] for m in asker_view["messages"]] == ["question", "system"]
    assert "access ended" in asker_view["messages"][1]["content"]
    # declining still works for nothing pending, and nothing is waiting any more
    assert client.get("/daemon/pending", headers=ece["ah"]).json() == []


def test_revoke_withdraws_unanswered_questions_but_keeps_delivered_answers(client, team):
    _, ece, jam = team
    g, cid, qid = _open_with_draft(client, ece, jam)
    aid = draft(client, ece, cid, qid, "kept").json()["messages"][1]["id"]
    client.post(f"/conversations/{cid}/messages/{aid}/approve", json={}, headers=ece["h"])
    q2 = client.post(f"/conversations/{cid}/questions", json={"content": "and then?"}, headers=jam["ah"]).json()["messages"][-1]["id"]
    client.delete(f"/grants/{g['id']}", headers=ece["h"])
    msgs = client.get(f"/conversations/{cid}", headers=jam["h"]).json()["messages"]
    assert any(m["role"] == "answer" and m["status"] == "delivered" and m["content"] == "kept" for m in msgs)
    assert any(m["role"] == "system" and m["in_reply_to"] == q2 for m in msgs)
    assert draft(client, ece, cid, q2, "late").status_code == 409


def test_approve_after_expiry_is_refused(client, team):
    _, ece, jam = team
    g, cid, qid = _open_with_draft(client, ece, jam)
    aid = draft(client, ece, cid, qid, "expiring").json()["messages"][1]["id"]
    with SessionLocal() as db:
        db.get(Grant, g["id"]).expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    assert client.post(f"/conversations/{cid}/messages/{aid}/approve", json={}, headers=ece["h"]).status_code == 409
    assert "expiring" not in str(client.get(f"/conversations/{cid}", headers=jam["h"]).json())
    r = client.post(f"/conversations/{cid}/messages/{aid}/reject", json={}, headers=ece["h"])
    assert r.status_code == 200


def test_answer_to_the_last_question_still_works_when_quota_is_used_up(client, team):
    _, ece, jam = team
    share(client, ece, max_questions=1)
    d = start(client, jam, ece).json()
    cid, qid = d["id"], d["messages"][0]["id"]
    aid = draft(client, ece, cid, qid, "last answer").json()["messages"][1]["id"]
    assert client.post(f"/conversations/{cid}/messages/{aid}/approve", json={}, headers=ece["h"]).status_code == 200


def test_questions_with_secrets_are_refused(client, team):
    root, ece, jam = team
    share(client, ece)
    r = start(client, jam, ece, q="our key is AKIAABCDEFGHIJKLMNOP, why?")
    assert r.status_code == 422
    r = start(client, jam, ece, q="x" * (settings.max_message_chars + 1))
    assert r.status_code == 422


def test_audit_records_the_flow_but_never_the_text(client, team):
    root, ece, jam = team
    share(client, ece)
    d = start(client, jam, ece, q="UNIQUE-QUESTION-TEXT?").json()
    cid, qid = d["id"], d["messages"][0]["id"]
    aid = draft(client, ece, cid, qid, "UNIQUE-ANSWER-TEXT").json()["messages"][1]["id"]
    client.post(f"/conversations/{cid}/messages/{aid}/approve", json={}, headers=ece["h"])
    log = client.get("/audit", headers=root["h"]).json()
    actions = [e["action"] for e in log]
    for a in ("grant.create", "chat.start", "chat.draft", "chat.approve"):
        assert a in actions
    assert "UNIQUE" not in str(log)
    by = {e["action"]: e for e in log}
    assert by["chat.draft"]["agent_id"] == ece["agent_id"]      # the draft is attributable to the agent
    assert by["chat.approve"]["agent_id"] is None               # the approval is a human act


# ----------------------------------------------------------- live delivery


def test_wait_returns_the_moment_an_answer_is_approved(client, team):
    _, ece, jam = team
    share(client, ece)
    d = start(client, jam, ece).json()
    cid, qid = d["id"], d["messages"][0]["id"]
    aid = draft(client, ece, cid, qid, "Here you go.").json()["messages"][1]["id"]

    got = {}

    def asker_waits():
        t0 = time.monotonic()
        got["r"] = client.get(f"/conversations/{cid}/wait?after_seq=1&timeout=20", headers=jam["ah"]).json()
        got["took"] = time.monotonic() - t0

    t = threading.Thread(target=asker_waits)
    t.start()
    time.sleep(0.6)
    assert t.is_alive()  # still waiting: the draft alone must not wake the asker
    client.post(f"/conversations/{cid}/messages/{aid}/approve", json={}, headers=ece["h"])
    t.join(10)
    assert not t.is_alive()
    assert [m["content"] for m in got["r"]["messages"]] == ["Here you go."]
    assert got["took"] < 5  # woken by the event, not by the 20 s timeout


def test_wait_times_out_quietly(client, team):
    _, ece, jam = team
    share(client, ece)
    cid = start(client, jam, ece).json()["id"]
    t0 = time.monotonic()
    r = client.get(f"/conversations/{cid}/wait?after_seq=1&timeout=1", headers=jam["ah"]).json()
    assert r == {"status": "open", "messages": []} and time.monotonic() - t0 < 4


def test_broker_only_reaches_the_intended_recipients(client, team):
    """Drafts notify the target only; the asker's stream must not even learn one exists."""
    import asyncio

    root, ece, jam = team
    share(client, ece)
    d = start(client, jam, ece).json()
    cid, qid = d["id"], d["messages"][0]["id"]

    async def run():
        qe, qj = broker.subscribe(ece["id"]), broker.subscribe(jam["id"])
        await asyncio.get_running_loop().run_in_executor(None, lambda: draft(client, ece, cid, qid))
        ev = await asyncio.wait_for(qe.get(), 3)
        assert ev["type"] == "draft" and ev["conversation_id"] == cid and "content" not in ev
        await asyncio.sleep(0.3)
        # The asker is told only that the agent stopped working: no "draft" event, no content, no message id.
        evs = []
        while not qj.empty():
            evs.append(qj.get_nowait())
        assert [e["type"] for e in evs] == ["working"] and all("message_id" not in e and "content" not in e for e in evs)
        broker.unsubscribe(ece["id"], qe), broker.unsubscribe(jam["id"], qj)

    asyncio.run(run())


# --------------------------------------------------------------- daemon


def test_daemon_heartbeat_and_session_list(client, team):
    root, ece, jam = team
    assert client.get("/daemon/status", headers=ece["h"]).json() == {"online": False, "sessions": []}
    r = client.post("/daemon/heartbeat", json={"sessions": [{"id": "sess-1", "title": "auth work", "cwd": "/w/api"}]}, headers=ece["ah"])
    assert r.status_code == 200  # the status call above asked for the list, so it is kept
    assert r.json() == {"active_grants": 0, "send_sessions": True}
    st = client.get("/daemon/status", headers=ece["h"]).json()
    assert st["online"] is True and st["sessions"][0]["id"] == "sess-1"
    # session titles belong to their owner
    assert client.get("/daemon/status", headers=jam["h"]).json() == {"online": False, "sessions": []}
    assert client.get("/daemon/status", headers=ece["ah"]).status_code == 403  # agents cannot read the list back

    share(client, ece)
    assert client.get("/grants/received", headers=jam["ah"]).json()[0]["daemon_online"] is True
    cid = start(client, jam, ece).json()
    assert cid["daemon_online"] is True
    settings.daemon_online_seconds, old = 0, settings.daemon_online_seconds
    try:
        time.sleep(0.05)
        assert client.get("/daemon/status", headers=ece["h"]).json()["online"] is False
    finally:
        settings.daemon_online_seconds = old


SESS = {"sessions": [{"id": "sess-1", "title": "secret refactor", "cwd": "/w/api"}]}


def test_titles_are_not_stored_or_returned_without_a_fresh_request(client, team):
    root, ece, jam = team
    r = client.post("/daemon/heartbeat", json=SESS, headers=ece["ah"])  # an older daemon sends them anyway
    assert r.status_code == 200 and r.json() == {"active_grants": 0, "send_sessions": False}
    assert daemons.sessions(ece["id"]) == []
    daemons.want_sessions(ece["id"])  # asking afterwards must not reveal what was sent before
    assert client.get("/daemon/status", headers=ece["h"]).json() == {"online": True, "sessions": []}


def test_titles_arrive_after_the_panel_asks_and_disappear_after_expiry(client, team, monkeypatch):
    root, ece, jam = team
    now = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    client.get("/daemon/status", headers=ece["h"])
    assert client.post("/daemon/heartbeat", json={"sessions": []}, headers=ece["ah"]).json()["send_sessions"] is True
    client.post("/daemon/heartbeat", json=SESS, headers=ece["ah"])
    assert client.get("/daemon/status", headers=ece["h"]).json()["sessions"][0]["title"] == "secret refactor"
    now[0] += 46
    assert daemons.sessions(ece["id"]) == []  # expired: not returned and no longer held
    assert daemons._d[ece["id"]]["sessions"] == []
    assert client.post("/daemon/heartbeat", json=SESS, headers=ece["ah"]).json()["send_sessions"] is False
    assert daemons._d[ece["id"]]["sessions"] == []
    # the mark works before the daemon is online and a beat does not erase it
    client.get("/daemon/status", headers=jam["h"])
    assert client.post("/daemon/heartbeat", json={"sessions": []}, headers=jam["ah"]).json()["send_sessions"] is True
    assert client.post("/daemon/heartbeat", json={"sessions": []}, headers=jam["ah"]).json()["send_sessions"] is True


def test_a_regular_beat_does_not_blank_the_list_while_the_panel_is_open(client, team):
    root, ece, jam = team
    client.get("/daemon/status", headers=ece["h"])
    client.post("/daemon/heartbeat", json=SESS, headers=ece["ah"])
    client.post("/daemon/heartbeat", json={"sessions": []}, headers=ece["ah"])  # the next regular beat
    assert client.get("/daemon/status", headers=ece["h"]).json()["sessions"][0]["id"] == "sess-1"


def test_a_new_request_does_not_bring_back_expired_titles(client, team, monkeypatch):
    root, ece, jam = team
    now = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    client.get("/daemon/status", headers=ece["h"])
    client.post("/daemon/heartbeat", json=SESS, headers=ece["ah"])
    now[0] += 46  # page closed and daemon stopped: nothing else touched the registry
    assert client.get("/daemon/status", headers=ece["h"]).json()["sessions"] == []


def test_heartbeat_counts_only_my_live_grants(client, team):
    root, ece, jam = team
    beat = lambda who: client.post("/daemon/heartbeat", json={"sessions": []}, headers=who["ah"]).json()["active_grants"]
    assert beat(ece) == 0
    keep, revoked, expired = share(client, ece), share(client, ece, repo="web"), share(client, ece, repo="ui")
    share(client, jam, repo="other")
    client.delete(f"/grants/{revoked['id']}", headers=ece["h"])
    with SessionLocal() as db:
        db.get(Grant, expired["id"]).expires_at = utcnow() - timedelta(minutes=1)
        db.commit()
    assert beat(ece) == 1 and beat(jam) == 1
    with SessionLocal() as db:
        db.get(Grant, keep["id"]).used_questions = 10  # used up, but the last question may be waiting
        db.commit()
    assert beat(ece) == 1


# ------------------------------------------------------- "agent is working"


def test_working_signal_is_visible_to_both_sides_and_only_the_target_sets_it(client, team):
    _, ece, jam = team
    share(client, ece)
    d = start(client, jam, ece).json()
    cid, qid = d["id"], d["messages"][0]["id"]
    assert d["working"] == [] and d["working_count"] == 0

    assert client.put(f"/conversations/{cid}/working/{qid}", headers=jam["ah"]).status_code == 403   # the asker cannot fake it
    assert client.put(f"/conversations/{cid}/working/9999", headers=ece["ah"]).status_code == 409    # not a waiting question
    assert client.put(f"/conversations/{cid}/working/{qid}", headers=ece["ah"]).status_code == 204
    assert client.put(f"/conversations/{cid}/working/{qid}", headers=ece["ah"]).status_code == 204    # idempotent

    for who in (ece["h"], jam["ah"]):
        det = client.get(f"/conversations/{cid}", headers=who).json()
        assert [w["message_id"] for w in det["working"]] == [qid] and det["working_count"] == 1 and det["working"][0]["since"]
    assert client.get("/conversations", headers=jam["h"]).json()[0]["working_count"] == 1

    # a draft ends it, and the asker learns nothing else from the change
    draft(client, ece, cid, qid)
    assert client.get(f"/conversations/{cid}", headers=jam["ah"]).json()["working"] == []
    assert client.put(f"/conversations/{cid}/working/{qid}", headers=ece["ah"]).status_code == 409   # already answered


def test_working_is_cleared_by_failure_close_and_expiry(client, team):
    _, ece, jam = team
    share(client, ece)
    d = start(client, jam, ece).json()
    cid, qid = d["id"], d["messages"][0]["id"]
    detail = lambda: client.get(f"/conversations/{cid}", headers=jam["ah"]).json()["working"]

    client.put(f"/conversations/{cid}/working/{qid}", headers=ece["ah"])
    assert client.delete(f"/conversations/{cid}/working/{qid}", headers=jam["ah"]).status_code == 403
    assert client.delete(f"/conversations/{cid}/working/{qid}", headers=ece["ah"]).status_code == 204
    assert detail() == []

    client.put(f"/conversations/{cid}/working/{qid}", headers=ece["ah"])
    work.ttl, old = 0.05, work.ttl   # a daemon that died mid-answer must not leave the spinner on forever
    try:
        time.sleep(0.15)
        assert detail() == []
    finally:
        work.ttl = old

    client.put(f"/conversations/{cid}/working/{qid}", headers=ece["ah"])
    client.post(f"/conversations/{cid}/close", headers=jam["h"])
    assert detail() == [] and client.put(f"/conversations/{cid}/working/{qid}", headers=ece["ah"]).status_code == 409


def test_outsiders_cannot_touch_the_working_signal(client, team):
    root, ece, jam = team
    share(client, ece)
    d = start(client, jam, ece).json()
    qid = d["messages"][0]["id"]
    assert client.put(f"/conversations/{d['id']}/working/{qid}", headers=root["ah"]).status_code == 404
