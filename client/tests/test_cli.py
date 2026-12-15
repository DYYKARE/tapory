import importlib.metadata
import json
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
from tap_mcp import api, cli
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


@pytest.fixture()
def config(tmp_path, monkeypatch):
    path = tmp_path / "tap" / "config.json"
    monkeypatch.setattr(api, "CONFIG_PATH", path)
    monkeypatch.delenv("TAP_TOKEN", raising=False)
    return path


def test_logout_removes_the_token_and_keeps_the_url(config, capsys):
    api.save_config("https://tap.example.com", "tpr_secret")
    assert cli.cmd_logout(args()) == 0
    assert json.loads(config.read_text()) == {"url": "https://tap.example.com"}
    assert "Signed out" in capsys.readouterr().out
    assert api.load_config()["token"] == ""


def test_logout_when_not_signed_in_is_not_an_error(config, capsys):
    assert cli.cmd_logout(args()) == 0
    assert "Not signed in" in capsys.readouterr().out
    assert not config.exists()
    api.save_config("https://tap.example.com", "tpr_secret")
    cli.cmd_logout(args())
    assert cli.cmd_logout(args()) == 0
    assert "Not signed in" in capsys.readouterr().out.splitlines()[-1]


def test_logout_warns_that_tap_token_still_wins(config, capsys, monkeypatch):
    api.save_config("https://tap.example.com", "tpr_secret")
    monkeypatch.setenv("TAP_TOKEN", "tpr_from_env")
    assert cli.cmd_logout(args()) == 0
    assert "TAP_TOKEN is still set" in capsys.readouterr().out


def test_version_prints_the_installed_version(monkeypatch, capsys):
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "9.8.7" if name == "tap-mcp" else "")
    monkeypatch.setattr(sys, "argv", ["tap", "--version"])
    with pytest.raises(SystemExit) as exit_:
        cli.main()
    assert exit_.value.code == 0
    assert capsys.readouterr().out == "tap 9.8.7\n"


def _not_installed(name):
    raise importlib.metadata.PackageNotFoundError(name)


def test_version_says_unknown_when_the_package_is_not_installed(monkeypatch, capsys):
    monkeypatch.setattr(importlib.metadata, "version", _not_installed)
    monkeypatch.setattr(sys, "argv", ["tap", "--version"])
    with pytest.raises(SystemExit) as exit_:
        cli.main()
    assert exit_.value.code == 0
    assert capsys.readouterr().out == "tap unknown\n"


def test_other_commands_still_run_without_package_metadata(monkeypatch, capsys):
    # The parser is built for every command, so a missing version must not stop them.
    monkeypatch.setattr(importlib.metadata, "version", _not_installed)
    monkeypatch.setattr(sys, "argv", ["tap", "--help"])
    with pytest.raises(SystemExit) as exit_:
        cli.main()
    assert exit_.value.code == 0
    assert "usage: tap" in capsys.readouterr().out
