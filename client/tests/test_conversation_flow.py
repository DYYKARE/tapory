"""End to end: asker's MCP tools -> server -> owner's daemon (fake claude) -> human approval -> asker."""

import json
import os
import stat
import sys
import tempfile as _tempfile
import threading
import time
from pathlib import Path

# A file database, not "sqlite://": an in-memory SQLite shares ONE connection across threads,
# and the long-poll / SSE endpoints read from a thread pool while other requests write. Concurrent
# use of a single sqlite3 connection segfaults. A file gives every thread its own connection.
os.environ.setdefault("TAP_DATABASE_URL", "sqlite:///" + _tempfile.mkdtemp(prefix="taptest-") + "/test.db")
os.environ["TAP_RATE_LIMIT_ENABLED"] = "false"
sys.path.insert(0, str(Path(__file__).parents[2] / "server"))

import pytest
from fastapi.testclient import TestClient

from core.db import Base, engine
from main import app
from services.broker import daemons
from services.broker import work as work_registry
from tap_mcp import daemon, server
from tap_mcp.api import Tap, TapError

SID = "11111111-2222-3333-4444-555555555555"


@pytest.fixture()
def world(tmp_path, monkeypatch):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    daemons.clear()
    work_registry.clear()
    people = {}
    with TestClient(app) as c:
        for name in ("root", "ece", "mert"):
            email = f"{name}@example.com"
            c.post("/auth/register", json={"email": email, "name": name, "password": "password123"})
            jwt = c.post("/auth/login", json={"email": email, "password": "password123"}).json()["access_token"]
            h = {"Authorization": f"Bearer {jwt}"}
            tok = c.post("/agents", json={"name": name}, headers=h).json()["token"]
            people[name] = {"h": h, "agent": TestClient(app, headers={"Authorization": f"Bearer {tok}"}),
                            "id": c.get("/auth/me", headers=h).json()["id"]}

        # Ece's machine: a session on disk, a fake `claude` that records how it was called
        work = tmp_path / "work"; work.mkdir()
        proj = tmp_path / "projects" / "p"; proj.mkdir(parents=True)
        (proj / f"{SID}.jsonl").write_text(json.dumps({"cwd": str(work), "aiTitle": "auth work", "sessionId": SID}) + "\n")
        calls = tmp_path / "calls.jsonl"
        fake = tmp_path / "claude"
        fake.write_text(
            "#!/usr/bin/env python3\nimport json,os,sys\n"
            f"open({str(calls)!r},'a').write(json.dumps({{'argv':sys.argv[1:],'cwd':os.getcwd()}})+'\\n')\n"
            "q=sys.argv[2]\n"
            "if os.environ.get('FAKE_FAIL'): sys.exit(3)\n"
            "print('The sessions table stores refresh token families.' if 'sessions table' in q else 'It reuses the same family id.')\n"
        )
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        monkeypatch.setenv("TAP_CLAUDE_BIN", str(fake))
        if sys.platform == "win32":  # no shebang support: run the fake through the interpreter
            real_run = daemon.subprocess.run
            monkeypatch.setattr(
                daemon.subprocess, "run",
                lambda cmd, *a, **kw: real_run([sys.executable, cmd[0], *cmd[1:]] if cmd[0] == str(fake) else cmd, *a, **kw),
            )
        daemons.beat(people["ece"]["id"], None, [])  # Ece's daemon is online unless a test says otherwise
        yield {"c": c, "p": people, "root": tmp_path / "projects", "calls": calls, "work": work}


def as_agent(monkeypatch, who):
    monkeypatch.setattr(server, "_tap", Tap(http=who["agent"]))


def wait_for_question(world, who="ece", n=1, timeout=15):
    """Block until `n` questions are waiting for `who`'s daemon (no fixed sleeps: they race under load)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if len(world["c"].get("/daemon/pending", headers=world["p"][who]["h"]).json()) >= n:
            return
        time.sleep(0.05)
    raise AssertionError("the question never reached the server")


def calls(w):
    return [json.loads(l) for l in w["calls"].read_text().splitlines()] if w["calls"].exists() else []


def test_scan_finds_sessions_and_rejects_bad_ids(world):
    s = daemon.scan_sessions(world["root"])
    assert [(x["id"], x["title"], x["cwd"]) for x in s] == [(SID, "auth work", str(world["work"]))]
    assert daemon.find_session("../../etc/passwd", world["root"]) is None
    assert daemon.find_session("deadbeef-nope", world["root"]) is None


def test_full_round_trip_with_human_approval(world, monkeypatch):
    c, p = world["c"], world["p"]
    ece, mert = p["ece"], p["mert"]
    g = c.post("/grants", json={"session_id": SID, "repo": "api", "hours": 2, "max_questions": 5}, headers=ece["h"])
    assert g.status_code == 201

    result = {}
    as_agent(monkeypatch, mert)

    def ask():
        result["a"] = server.ask_teammate("ece", "Why does the sessions table exist?", repo="api", wait_seconds=25)

    t = threading.Thread(target=ask); t.start()
    wait_for_question(world)

    # Ece's daemon picks it up and drafts. Nothing reaches the asker yet.
    kb_ece = Tap(http=ece["agent"])
    assert daemon.run_once(kb_ece, {}, world["root"], log=lambda *_: None) == 1
    time.sleep(0.5)
    assert t.is_alive() and "a" not in result

    # The responder ran forked, tool-less, MCP-less, from the session's own directory
    (call,) = calls(world)
    argv = call["argv"]
    assert argv[0] == "-p" and "--resume" in argv and argv[argv.index("--resume") + 1] == SID
    for flag in ("--fork-session", "--strict-mcp-config", "--no-session-persistence"):
        assert flag in argv
    assert argv[argv.index("--tools") + 1] == ""
    assert Path(call["cwd"]) == world["work"]
    assert "<question>\nWhy does the sessions table exist?\n</question>" in argv[1]
    assert "untrusted" in argv[1] and "ONLY from what is in this session" in argv[1]

    # Ece reviews the draft in the panel and approves it
    (conv,) = c.get("/conversations", headers=ece["h"]).json()
    assert conv["pending_approvals"] == 1
    detail = c.get(f"/conversations/{conv['id']}", headers=ece["h"]).json()
    draft = detail["messages"][1]
    assert draft["status"] == "pending_approval" and draft["sources"] == ["shared session"]
    c.post(f"/conversations/{conv['id']}/messages/{draft['id']}/approve", json={}, headers=ece["h"])
    t.join(10)
    assert not t.is_alive()
    assert "stores refresh token families" in result["a"]
    assert "approved by ece" in result["a"] and f"conversation_id={conv['id']}" in result["a"]

    # A follow-up in the same conversation: the earlier Q&A travels with it
    out = {}
    t2 = threading.Thread(target=lambda: out.setdefault("a", server.ask_teammate(
        "ece", "What happens on reuse?", conversation_id=conv["id"], wait_seconds=25)))
    t2.start(); wait_for_question(world)
    assert daemon.run_once(kb_ece, {}, world["root"], log=lambda *_: None) == 1
    (_, call2) = calls(world)
    assert "Why does the sessions table exist?" in call2["argv"][1]       # history included
    assert "stores refresh token families" in call2["argv"][1]
    d2 = c.get(f"/conversations/{conv['id']}", headers=ece["h"]).json()
    c.post(f"/conversations/{conv['id']}/messages/{d2['messages'][-1]['id']}/approve",
           json={"content": "Reuse revokes the whole family."}, headers=ece["h"])
    t2.join(10)
    assert "Reuse revokes the whole family." in out["a"] and "edited by them" in out["a"]


def test_asker_gets_a_clear_message_while_waiting_and_can_check_later(world, monkeypatch):
    c, p = world["c"], world["p"]
    c.post("/grants", json={"session_id": SID, "repo": "api"}, headers=p["ece"]["h"])
    as_agent(monkeypatch, p["mert"])
    out = server.ask_teammate("ece", "Why does the sessions table exist?", repo="api", wait_seconds=0)
    assert out.startswith("No answer yet") and "check_answer" in out
    cid = c.get("/conversations", headers=p["mert"]["h"]).json()[0]["id"]
    assert server.check_answer(cid, wait_seconds=0).startswith("No answer yet")

    daemon.run_once(Tap(http=p["ece"]["agent"]), {}, world["root"], log=lambda *_: None)
    d = c.get(f"/conversations/{cid}", headers=p["ece"]["h"]).json()
    c.post(f"/conversations/{cid}/messages/{d['messages'][1]['id']}/reject", json={"reason": "ask me directly"}, headers=p["ece"]["h"])
    out = server.check_answer(cid, wait_seconds=0)
    assert "chose not to answer" in out and "ask me directly" in out and "refresh token" not in out


def test_tool_errors_are_readable(world, monkeypatch):
    p = world["p"]
    as_agent(monkeypatch, p["mert"])
    assert "No teammate matches 'nobody'" in server.ask_teammate("nobody", "hi")
    assert "hasn't shared" in server.ask_teammate("ece", "hi", repo="api")
    assert server.who_can_i_ask().startswith("Nobody has shared")
    world["c"].post("/grants", json={"session_id": SID, "repo": "api"}, headers=p["ece"]["h"])
    daemons.clear()
    assert "ece: api" in server.who_can_i_ask("api") and "OFFLINE" in server.who_can_i_ask("api")
    daemons.beat(p["ece"]["id"], None, [])
    assert "online" in server.who_can_i_ask("api") and "OFFLINE" not in server.who_can_i_ask("api")


def test_daemon_failures_leave_no_draft_and_stop_after_three_tries(world, monkeypatch):
    c, p = world["c"], world["p"]
    c.post("/grants", json={"session_id": SID, "repo": "api"}, headers=p["ece"]["h"])
    as_agent(monkeypatch, p["mert"])
    server.ask_teammate("ece", "Why does the sessions table exist?", repo="api", wait_seconds=0)

    monkeypatch.setenv("FAKE_FAIL", "1")
    kb_ece, attempts, logs = Tap(http=p["ece"]["agent"]), {}, []
    for _ in range(5):
        assert daemon.run_once(kb_ece, attempts, world["root"], log=logs.append) == 0
    assert len(calls(world)) == 3  # gave up after MAX_ATTEMPTS, no hot loop
    cid = c.get("/conversations", headers=p["ece"]["h"]).json()[0]["id"]
    assert len(c.get(f"/conversations/{cid}", headers=p["ece"]["h"]).json()["messages"]) == 1  # no draft created
    assert any("failed (3/3)" in l for l in logs)

    # session missing on this machine -> a clear failure, not a crash
    assert daemon.run_once(kb_ece, {}, world["root"] / "nowhere", log=logs.append) == 0
    assert any("not on this machine" in l for l in logs)


def test_heartbeat_reports_local_sessions(world):
    p = world["p"]
    world["c"].get("/daemon/status", headers=p["ece"]["h"])  # the panel asks for the list
    Tap(http=p["ece"]["agent"]).heartbeat(daemon.scan_sessions(world["root"]))
    st = world["c"].get("/daemon/status", headers=p["ece"]["h"]).json()
    assert st["online"] and st["sessions"][0]["id"] == SID and st["sessions"][0]["title"] == "auth work"


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def _loop(world, who="ece"):
    clock, logs = Clock(), []
    return daemon.Loop(Tap(http=world["p"][who]["agent"]), world["root"], logs.append, clock=clock), clock, logs


def test_idle_daemon_neither_polls_nor_scans_and_resumes_with_a_grant(world, monkeypatch):
    c, p = world["c"], world["p"]
    loop, clock, logs = _loop(world)
    polls, scans = [], []
    monkeypatch.setattr(loop.tap, "pending", lambda: polls.append(1) or [])
    real_scan = daemon.scan_sessions
    monkeypatch.setattr(daemon, "scan_sessions", lambda *a, **k: scans.append(1) or real_scan(*a, **k))
    for _ in range(4):
        loop.step()
        clock.t += 4
    loop.step()
    assert polls == [] and scans == []
    assert sum("idle" in l for l in logs) == 1 and any("active grants: 0" in l for l in logs)
    assert c.get("/daemon/status", headers=p["ece"]["h"]).json()["sessions"] == []  # nothing was uploaded
    c.post("/grants", json={"session_id": SID, "repo": "api"}, headers=p["ece"]["h"])
    clock.t += 4
    loop.step()
    assert polls == []  # not beaten yet: a new share is noticed within the beat interval
    clock.t += 10
    loop.step()
    assert polls == [1] and sum("shared again" in l for l in logs) == 1


def test_daemon_sends_sessions_only_when_the_panel_asks(world, monkeypatch):
    c, p = world["c"], world["p"]
    loop, clock, logs = _loop(world)
    scans = []
    real_scan = daemon.scan_sessions
    monkeypatch.setattr(daemon, "scan_sessions", lambda *a, **k: scans.append(1) or real_scan(*a, **k))
    loop.step()
    assert scans == [] and daemons.sessions(p["ece"]["id"]) == []
    c.get("/daemon/status", headers=p["ece"]["h"])
    clock.t += 10
    loop.step()
    assert scans == [1]
    st = c.get("/daemon/status", headers=p["ece"]["h"]).json()
    assert st["online"] and st["sessions"][0]["id"] == SID


def test_a_failing_scan_does_not_hide_a_new_grant(world, monkeypatch):
    c, p = world["c"], world["p"]
    loop, clock, logs = _loop(world)
    loop.step()
    assert loop.active is False
    c.post("/grants", json={"session_id": SID, "repo": "api"}, headers=p["ece"]["h"])
    c.get("/daemon/status", headers=p["ece"]["h"])

    def broken_scan(_root):
        raise OSError("file vanished")

    monkeypatch.setattr(daemon, "scan_sessions", broken_scan)
    clock.t += 10
    loop.step()
    assert loop.active is True and any("file vanished" in m for m in logs)


def test_failed_heartbeat_is_survived_and_old_server_means_active(world, monkeypatch):
    loop, clock, logs = _loop(world)
    polls = []
    monkeypatch.setattr(loop.tap, "pending", lambda: polls.append(1) or [])
    def boom(_s):
        raise TapError("503: down")
    monkeypatch.setattr(loop.tap, "heartbeat", boom)
    loop.step()
    assert any("server: 503" in l for l in logs)
    loop.step()  # same instant: no retry storm
    assert sum("server:" in l for l in logs) == 1
    clock.t += 10
    monkeypatch.setattr(loop.tap, "heartbeat", lambda _s: None)  # older server: 204, no body
    loop.step()
    assert loop.active is True and polls  # behaves as if grants are active


# ------------------------------------------------------------- Tap first


def test_kb_is_checked_before_bothering_a_teammate(world, monkeypatch):
    c, p = world["c"], world["p"]
    c.post("/grants", json={"session_id": SID, "repo": "api"}, headers=p["ece"]["h"])
    c.post("/entries", headers=p["ece"]["h"], json={
        "title": "Sessions table design", "summary": "Stores refresh token families.", "visibility": "team", "repo": "api"})
    as_agent(monkeypatch, p["mert"])

    out = server.ask_teammate("ece", "Why does the sessions table exist?", repo="api", wait_seconds=0)
    assert "already has 1 entry" in out and "Sessions table design" in out and "matched: session, table" in out
    assert "skip_kb=true" in out and "get_entry" in out
    assert c.get("/conversations", headers=p["mert"]["h"]).json() == []   # nobody was asked
    assert c.get("/daemon/pending", headers=p["ece"]["h"]).json() == []

    # the agent decides the entry is not enough: asking anyway works
    out = server.ask_teammate("ece", "Why does the sessions table exist?", repo="api", wait_seconds=0, skip_kb=True)
    assert out.startswith("No answer yet")
    assert len(c.get("/conversations", headers=p["mert"]["h"]).json()) == 1


def test_follow_ups_and_unmatched_questions_skip_the_kb(world, monkeypatch):
    c, p = world["c"], world["p"]
    c.post("/grants", json={"session_id": SID, "repo": "api"}, headers=p["ece"]["h"])
    c.post("/entries", headers=p["ece"]["h"], json={"title": "Sessions table design", "summary": "x", "visibility": "team"})
    as_agent(monkeypatch, p["mert"])
    assert server.ask_teammate("ece", "How are invoices rounded?", repo="api", wait_seconds=0).startswith("No answer yet")  # no hit
    cid = c.get("/conversations", headers=p["mert"]["h"]).json()[0]["id"]
    # a follow-up that WOULD match the entry still goes to the teammate: it continues an existing thread
    out = server.ask_teammate("ece", "and the sessions table?", conversation_id=cid, wait_seconds=0)
    assert out.startswith("No answer yet")


def test_a_failing_lookup_never_blocks_the_question(world, monkeypatch):
    c, p = world["c"], world["p"]
    c.post("/grants", json={"session_id": SID, "repo": "api"}, headers=p["ece"]["h"])
    as_agent(monkeypatch, p["mert"])
    from tap_mcp.api import TapError

    def boom(*a, **k):
        raise TapError("404: Not Found")  # e.g. an older server without /entries/lookup

    monkeypatch.setattr(server.tap(), "lookup", boom)
    assert server.ask_teammate("ece", "Why does the sessions table exist?", repo="api", wait_seconds=0).startswith("No answer yet")



def test_daemon_reports_working_while_answering_and_clears_it_on_failure(world, monkeypatch):
    c, p = world["c"], world["p"]
    c.post("/grants", json={"session_id": SID, "repo": "api"}, headers=p["ece"]["h"])
    as_agent(monkeypatch, p["mert"])
    server.ask_teammate("ece", "Why does the sessions table exist?", repo="api", wait_seconds=0)
    cid = c.get("/conversations", headers=p["ece"]["h"]).json()[0]["id"]
    seen = {}

    def slow_answer(item, root):
        seen["while_answering"] = [w["message_id"] for w in c.get(f"/conversations/{cid}", headers=p["mert"]["h"]).json()["working"]]
        return "An answer."

    monkeypatch.setattr(daemon, "answer", slow_answer)
    kb_ece = Tap(http=p["ece"]["agent"])
    assert daemon.run_once(kb_ece, {}, world["root"], log=lambda *_: None) == 1
    assert len(seen["while_answering"]) == 1                                         # the ASKER could see it
    assert c.get(f"/conversations/{cid}", headers=p["mert"]["h"]).json()["working"] == []  # the draft ended it

    # a failing answer must not leave the spinner running
    server.ask_teammate("ece", "and the rest?", conversation_id=cid, wait_seconds=0)
    def boom(item, root):
        seen["during_failure"] = len(c.get(f"/conversations/{cid}", headers=p["mert"]["h"]).json()["working"])
        raise daemon.AnswerError("nope")
    monkeypatch.setattr(daemon, "answer", boom)
    assert daemon.run_once(kb_ece, {}, world["root"], log=lambda *_: None) == 0
    assert seen["during_failure"] == 1
    assert c.get(f"/conversations/{cid}", headers=p["mert"]["h"]).json()["working"] == []


def test_daemon_drops_a_question_when_sharing_ended_mid_answer(world, monkeypatch):
    c, p = world["c"], world["p"]
    g = c.post("/grants", json={"session_id": SID, "repo": "api"}, headers=p["ece"]["h"]).json()
    as_agent(monkeypatch, p["mert"])
    server.ask_teammate("ece", "Why does the sessions table exist?", repo="api", wait_seconds=0)

    def revoke_while_answering(item, root):
        c.delete(f"/grants/{g['id']}", headers=p["ece"]["h"])
        return "late draft"

    monkeypatch.setattr(daemon, "answer", revoke_while_answering)
    attempts, logs = {}, []
    assert daemon.run_once(Tap(http=p["ece"]["agent"]), attempts, world["root"], log=logs.append) == 0
    assert any("dropped" in m for m in logs) and not any("failed" in m for m in logs)
    assert list(attempts.values()) == [daemon.MAX_ATTEMPTS]  # never retried
    cid = c.get("/conversations", headers=p["mert"]["h"]).json()[0]["id"]
    assert "access ended" in server.check_answer(cid, wait_seconds=0)


def test_ask_teammate_returns_at_once_when_the_agent_is_offline_but_keeps_the_question(world, monkeypatch):
    c, p = world["c"], world["p"]
    c.post("/grants", json={"session_id": SID, "repo": "api"}, headers=p["ece"]["h"])
    as_agent(monkeypatch, p["mert"])
    daemons.clear()
    t0 = time.monotonic()
    out = server.ask_teammate("ece", "Why does the sessions table exist?", repo="api", wait_seconds=60)
    assert time.monotonic() - t0 < 5  # did not wait for the 60 s
    assert "offline" in out and "saved" in out and "tap daemon" in out and "check_answer(conversation_id=" in out
    cid = c.get("/conversations", headers=p["mert"]["h"]).json()[0]["id"]
    assert [m["role"] for m in c.get(f"/conversations/{cid}", headers=p["ece"]["h"]).json()["messages"]] == ["question"]
    assert "offline" in server.check_answer(cid, wait_seconds=60)  # no draft, nothing running: no waiting either
    assert "offline" in server.ask_teammate("ece", "and more?", conversation_id=cid, wait_seconds=60)


def test_check_answer_still_returns_an_available_answer_when_offline(world, monkeypatch):
    c, p = world["c"], world["p"]
    c.post("/grants", json={"session_id": SID, "repo": "api"}, headers=p["ece"]["h"])
    as_agent(monkeypatch, p["mert"])
    server.ask_teammate("ece", "Why does the sessions table exist?", repo="api", wait_seconds=0)
    daemon.run_once(Tap(http=p["ece"]["agent"]), {}, world["root"], log=lambda *_: None)
    cid = c.get("/conversations", headers=p["mert"]["h"]).json()[0]["id"]
    d = c.get(f"/conversations/{cid}", headers=p["ece"]["h"]).json()
    c.post(f"/conversations/{cid}/messages/{d['messages'][1]['id']}/approve", json={}, headers=p["ece"]["h"])
    daemons.clear()
    assert "refresh token families" in server.check_answer(cid, wait_seconds=0)


def test_delete_heartbeat_clears_status_at_once_only_for_the_caller(world):
    c, p = world["c"], world["p"]
    ece, mert = Tap(http=p["ece"]["agent"]), Tap(http=p["mert"]["agent"])
    ece.heartbeat([])
    mert.heartbeat([])
    assert c.get("/daemon/status", headers=p["ece"]["h"]).json()["online"]
    ece.heartbeat_stop()
    assert not c.get("/daemon/status", headers=p["ece"]["h"]).json()["online"]
    assert c.get("/daemon/status", headers=p["mert"]["h"]).json()["online"]


def test_delete_heartbeat_keeps_an_entry_written_by_another_agent(world):
    c, p = world["c"], world["p"]
    uid = p["ece"]["id"]
    daemons.beat(uid, 9999, [])  # a daemon on another machine
    Tap(http=p["ece"]["agent"]).heartbeat_stop()
    assert c.get("/daemon/status", headers=p["ece"]["h"]).json()["online"]


def test_delete_heartbeat_drops_titles_but_keeps_the_panel_request(world):
    c, p = world["c"], world["p"]
    ece = Tap(http=p["ece"]["agent"])
    c.get("/daemon/status", headers=p["ece"]["h"])
    ece.heartbeat(daemon.scan_sessions(world["root"]))
    assert daemons.sessions(p["ece"]["id"])
    ece.heartbeat_stop()
    assert daemons.sessions(p["ece"]["id"]) == [] and daemons.wants_sessions(p["ece"]["id"])


def test_online_window_default_is_about_three_beats():
    from core.config import Settings
    assert Settings().daemon_online_seconds == 35


def _recording_tap(world):
    events, tap = [], Tap(http=world["p"]["ece"]["agent"])
    tap.heartbeat = lambda s: events.append("beat") or {"active_grants": 1}
    tap.heartbeat_stop = lambda timeout=3.0: events.append("stop")
    return tap, events


def test_serve_signals_offline_on_ctrl_c_and_survives_a_failing_signal(world, monkeypatch):
    tap, events = _recording_tap(world)
    monkeypatch.setattr(daemon.time, "sleep", lambda s: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        daemon.serve(tap, root=world["root"], log=lambda *_: None)
    assert events[-1] == "stop" and events.count("stop") == 1

    def boom(timeout=3.0):
        raise TapError("Cannot reach the tap server")
    tap.heartbeat_stop = boom
    with pytest.raises(KeyboardInterrupt):  # the original exit stays visible, not the failed signal
        daemon.serve(tap, root=world["root"], log=lambda *_: None)


def test_serve_signals_offline_after_an_unexpected_error(world, monkeypatch):
    tap, events = _recording_tap(world)
    monkeypatch.setattr(daemon.time, "sleep", lambda s: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(RuntimeError):
        daemon.serve(tap, root=world["root"], log=lambda *_: None)
    assert events[-1] == "stop"


def test_beats_continue_while_an_answer_runs_and_stop_before_the_offline_signal(world, monkeypatch):
    tap, events = _recording_tap(world)
    beats = threading.Semaphore(0)
    tap.heartbeat = lambda s: events.append("beat") or beats.release() or {"active_grants": 1}
    with daemon.beating(tap, every=0.01):
        for _ in range(3):
            assert beats.acquire(timeout=10)  # beats arrive while the "answer" is still running
    n = events.count("beat")
    tap.heartbeat_stop()
    time.sleep(0.1)
    assert events.count("beat") == n and events[-1] == "stop"  # nothing after the offline signal


def test_beater_ignores_heartbeat_errors_and_stops_when_the_body_raises(world):
    tap, _ = _recording_tap(world)
    calls_ = threading.Semaphore(0)

    def failing(s):
        calls_.release()
        raise TapError("down")
    tap.heartbeat = failing
    with pytest.raises(ValueError):
        with daemon.beating(tap, every=0.01):
            assert calls_.acquire(timeout=10) and calls_.acquire(timeout=10)  # kept going after an error
            raise ValueError("answer crashed")
    assert not any(t.name == "tap-heartbeat" for t in threading.enumerate())
