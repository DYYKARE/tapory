"""Integration tests: the MCP tools against the real server app, in-process.

Run from the server venv (it has both the app and the client installed):
    server/.venv/bin/python -m pytest client/tests
"""

import os
import sys
from pathlib import Path

import tempfile as _tempfile

# A file database, not "sqlite://": an in-memory SQLite shares ONE connection across threads,
# and the long-poll / SSE endpoints read from a thread pool while other requests write. Concurrent
# use of a single sqlite3 connection segfaults. A file gives every thread its own connection.
os.environ.setdefault("TAP_DATABASE_URL", "sqlite:///" + _tempfile.mkdtemp(prefix="taptest-") + "/test.db")
os.environ["TAP_RATE_LIMIT_ENABLED"] = "false"
sys.path.insert(0, str(Path(__file__).parents[2] / "server"))

import pytest
from fastapi.testclient import TestClient

from ...server.core.db import Base, engine
from ...server.main import app
from tap_mcp import server
from tap_mcp.api import Tap, TapError


@pytest.fixture()
def agent_tokens():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    tokens = {}
    with TestClient(app) as c:
        for name in ("ali", "veli"):
            email = f"{name}@example.com"
            c.post("/auth/register", json={"email": email, "name": name, "password": "password123"})
            jwt = c.post("/auth/login", json={"email": email, "password": "password123"}).json()
            h = {"Authorization": f"Bearer {jwt['access_token']}"}
            tokens[name] = c.post("/agents", json={"name": name + "-cli"}, headers=h).json()["token"]
        yield c, tokens


def use(monkeypatch, client, token):
    http = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    monkeypatch.setattr(server, "_tap", Tap(http=http))


def test_publish_then_search_and_read(monkeypatch, agent_tokens):
    _, tokens = agent_tokens
    use(monkeypatch, None, tokens["ali"])
    out = server.publish_summary(
        title="Auth refactor", summary="Moved sessions to JWT.", decision="JWT over cookies",
        repo="api", files=["app/auth.py"], tags=["auth"], visibility="team",
    )
    assert out.startswith("Published as #1")

    use(monkeypatch, None, tokens["veli"])
    found = server.search_tap(query="jwt")
    assert "Auth refactor" in found and "ali" in found
    full = server.get_entry(1)
    assert "Decision: JWT over cookies" in full and "app/auth.py" in full
    assert "ali" in server.list_people() and "veli" in server.list_people()


def test_private_entries_stay_private_through_the_tools(monkeypatch, agent_tokens):
    _, tokens = agent_tokens
    use(monkeypatch, None, tokens["ali"])
    server.publish_summary(title="secret plan", summary="draft")  # default private
    use(monkeypatch, None, tokens["veli"])
    assert server.search_tap() == "No matching entries."
    assert server.get_entry(1).startswith("Error: 404")


def test_server_errors_are_returned_not_raised(monkeypatch, agent_tokens):
    _, tokens = agent_tokens
    use(monkeypatch, None, tokens["ali"])
    out = server.publish_summary(title="t", summary="password = hunter2hunter2")
    assert out.startswith("Error: 422") and "secrets" in out


def test_unconfigured_client_raises(monkeypatch, tmp_path):
    from tap_mcp import api

    # No importlib.reload here: it would swap TapError for a new class and break
    # every `except TapError` bound earlier (and so every test that runs after this one).
    monkeypatch.setattr(api, "CONFIG_PATH", tmp_path / "none.json")
    monkeypatch.delenv("TAP_URL", raising=False)
    monkeypatch.delenv("TAP_TOKEN", raising=False)
    with pytest.raises(TapError):
        api.Tap()
