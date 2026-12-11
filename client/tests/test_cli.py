import importlib.metadata
import os
import sys
import tempfile as _tempfile
from argparse import Namespace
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
from tap_mcp import cli
from tap_mcp.api import TapError


@pytest.fixture()
def env(tmp_path, monkeypatch):
    home, proj = tmp_path / "home", tmp_path / "proj"
    home.mkdir(), proj.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(proj)
    calls = []
    monkeypatch.setattr(cli.shutil, "which", lambda _: "/usr/bin/claude")
    monkeypatch.setattr(cli.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or Namespace(returncode=0))
    return home, proj, calls


def args(**kw):
    return Namespace(**{"scope": "local", "yes": False, "dry_run": False, **kw})


def test_dry_run_changes_nothing(env, capsys):
    home, proj, calls = env
    assert cli.cmd_install(args(dry_run=True)) == 0
    assert calls == [] and not (proj / ".claude").exists() and not (home / ".claude").exists()
    assert "--scope local" in capsys.readouterr().out


def test_default_scope_is_local_and_never_touches_home(env, monkeypatch):
    home, proj, calls = env
    monkeypatch.setattr("builtins.input", lambda _: "y")
    assert cli.cmd_install(args()) == 0
    assert (proj / ".claude" / "commands" / "tap-publish.md").exists()
    assert not (home / ".claude").exists()
    assert calls[0][:5] == ["claude", "mcp", "add", "--scope", "local"]


def test_declining_aborts_without_writing(env, monkeypatch):
    home, proj, calls = env
    monkeypatch.setattr("builtins.input", lambda _: "n")
    assert cli.cmd_install(args()) == 1
    assert calls == [] and not (proj / ".claude").exists()


def test_user_scope_writes_home_and_existing_file_is_not_clobbered(env, monkeypatch):
    home, proj, calls = env
    existing = home / ".claude" / "commands" / "tap-publish.md"
    existing.parent.mkdir(parents=True)
    existing.write_text("my own version")
    answers = iter(["y", "n"])  # proceed, then refuse overwrite
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert cli.cmd_install(args(scope="user")) == 0
    assert existing.read_text() == "my own version"


def test_uninstall_removes_command_file(env, monkeypatch):
    _, proj, calls = env
    monkeypatch.setattr("builtins.input", lambda _: "n")
    f = proj / ".claude" / "commands" / "tap-publish.md"
    f.parent.mkdir(parents=True)
    f.write_text("x")
    assert cli.cmd_uninstall(args()) == 1  # asks, and we gave no "yes"
    assert cli.cmd_uninstall(args(yes=True)) == 0 and not f.exists()
    assert calls[-1] == ["claude", "mcp", "remove", "--scope", "local", "tap"]


def test_register_and_login_flow_against_server():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as http:
        with pytest.raises(TapError, match="tap register"):
            cli.authenticate(http, "a@example.com", "password123", "laptop")  # no account yet
        token = cli.authenticate(http, "a@example.com", "password123", "laptop", name="Ali")
        assert token.startswith("tpr_")
        with pytest.raises(TapError, match="Registration failed"):
            cli.authenticate(http, "a@example.com", "password123", "laptop", name="Ali")  # duplicate


def test_token_login_accepts_a_real_token_and_rejects_a_bad_one():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as http:
        http.post("/auth/register", json={"email": "a@example.com", "name": "Ali", "password": "password123"})
        jwt = http.post("/auth/login", json={"email": "a@example.com", "password": "password123"}).json()["access_token"]
        token = http.post("/agents", json={"name": "x"}, headers={"Authorization": f"Bearer {jwt}"}).json()["token"]
        assert cli.check_token(http, token)["name"] == "Ali"
        with pytest.raises(TapError, match="not accepted"):
            cli.check_token(http, "tpr_wrong")


def test_version_prints_the_installed_version(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["tap", "--version"])
    with pytest.raises(SystemExit) as exit_:
        cli.main()
    assert exit_.value.code == 0
    assert capsys.readouterr().out == f"tap {importlib.metadata.version('tap-mcp')}\n"
