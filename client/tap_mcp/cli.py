"""`tap` command: register, log in, and (optionally) wire the MCP server + /tap-publish into Claude Code."""

import argparse
import getpass
import importlib.metadata
import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx

from . import api
from .api import Tap, TapError, clear_token, load_config, save_config

COMMAND_SRC = Path(__file__).parent / "tap-publish.md"

# --- account -----------------------------------------------------------------

def authenticate(http: httpx.Client, email: str, password: str, agent_name: str, name: str | None = None) -> str:
    """Optionally register, log in, and mint an agent token. Returns the token."""
    if name:
        r = http.post("/auth/register", json={"email": email, "name": name, "password": password})
        if r.status_code != 201:
            raise TapError(f"Registration failed: {r.json().get('detail', r.text)}")
    r = http.post("/auth/login", json={"email": email, "password": password})
    if r.status_code != 200:
        hint = " (no account yet? use `tap register`)" if r.status_code == 401 else ""
        raise TapError(f"Login failed: {r.json().get('detail', r.text)}{hint}")
    auth = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = http.post("/agents", json={"name": agent_name, "repos": []}, headers=auth)
    r.raise_for_status()
    return r.json()["token"]


def _account(args, register: bool) -> int:
    url = args.url.rstrip("/")
    email = args.email or input("Email: ")
    name = None
    if register:
        name = args.name or input("Name: ")
        password = getpass.getpass("Password (min 8 chars): ")
        if password != getpass.getpass("Repeat password: "):
            print("Passwords do not match.", file=sys.stderr)
            return 1
    else:
        password = getpass.getpass("Password: ")
    try:
        with httpx.Client(base_url=url, timeout=15) as http:
            token = authenticate(http, email, password, args.agent_name, name)
    except TapError as e:
        print(e, file=sys.stderr)
        return 1
    except httpx.HTTPError as e:
        print(f"Cannot reach {url}: {e}", file=sys.stderr)
        return 1
    save_config(url, token)
    print(f"Done. Registered agent '{args.agent_name}'; token saved to ~/.config/tap/config.json")
    return 0


def check_token(http: httpx.Client, token: str) -> dict:
    r = http.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    if r.status_code != 200:
        raise TapError("That token was not accepted by the server.")
    return r.json()


def cmd_login(args) -> int:
    if args.token:  # SSO-only servers: create the token in the panel (Agents page), paste it here
        url = args.url.rstrip("/")
        try:
            with httpx.Client(base_url=url, timeout=15) as http:
                me = check_token(http, args.token)
        except TapError as e:
            print(e, file=sys.stderr)
            return 1
        except httpx.HTTPError as e:
            print(f"Cannot reach {url}: {e}", file=sys.stderr)
            return 1
        save_config(url, args.token)
        print(f"Done. Signed in as {me['name']}; token saved to ~/.config/tap/config.json")
        return 0
    return _account(args, register=False)


def cmd_register(args) -> int:
    return _account(args, register=True)

def cmd_whoami(_args) -> int:
    try:
        me = Tap().me()
    except TapError as e:
        print(e, file=sys.stderr)
        return 1
    print(f"{me['name']} <{me['email']}> @ {load_config()['url']}")
    return 0

def cmd_logout(_args) -> int:
    if clear_token():
        print(f"Signed out: removed the saved token from {api.CONFIG_PATH}.")
    else:
        print("Not signed in: there is no saved token to remove.")
    if os.environ.get("TAP_TOKEN"):
        print("TAP_TOKEN is still set in your environment, and it is used instead of the file. Unset it to sign out fully.")
    return 0


# --- Claude Code integration (opt-in) ----------------------------------------


def _targets(scope: str) -> tuple[list[str], Path]:
    mcp_cmd = ["claude", "mcp", "add", "--scope", scope, "tap", "--", sys.executable, "-m", "tap_mcp.server"]
    base = Path.home() if scope == "user" else Path.cwd()
    return mcp_cmd, base / ".claude" / "commands" / "tap-publish.md"

def _confirm(question: str, yes: bool) -> bool:
    return yes or input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def cmd_install(args) -> int:
    """Register the MCP server with Claude Code and add the /tap-publish command.

    Nothing is written without confirmation; --dry-run only prints the plan.
    """
    mcp_cmd, dest = _targets(args.scope)
    where = {"local": "this project, private to you", "project": "this project, shared via .mcp.json",
             "user": "ALL your projects (global)"}[args.scope]
    print(f"Scope: {args.scope} — {where}")
    print("Will run: ", " ".join(mcp_cmd))
    print("Will write:", dest)
    if args.dry_run:
        print("(dry run, nothing changed)")
        return 0
    if not _confirm("Proceed?", args.yes):
        print("Aborted.")
        return 1

    if shutil.which("claude"):
        if subprocess.run(mcp_cmd).returncode != 0:
            print("`claude mcp add` failed (already registered? try `tap uninstall` first).", file=sys.stderr)
            return 1
    else:
        print("`claude` not found; skipped MCP registration.", file=sys.stderr)

    src = COMMAND_SRC.read_text()
    if dest.exists() and dest.read_text() == src:
        print(f"{dest} is already up to date.")
    elif dest.exists() and not _confirm(f"{dest} exists and differs. Overwrite?", args.yes):
        print("Left the existing command file untouched.")
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(src)
        print(f"Installed /tap-publish to {dest}")
    return 0

def cmd_uninstall(args) -> int:
    _, dest = _targets(args.scope)
    print(f"Will run: claude mcp remove --scope {args.scope} tap")
    print("Will delete:", dest)
    if not _confirm("Proceed?", args.yes):
        print("Aborted.")
        return 1
    if shutil.which("claude"):
        subprocess.run(["claude", "mcp", "remove", "--scope", args.scope, "tap"])
    dest.unlink(missing_ok=True)
    return 0


def cmd_daemon(args) -> int:
    from . import daemon
    from .api import Tap

    try:
        tap = Tap()
        me = tap.me()
    except TapError as e:
        print(f"Cannot start: {e}")
        return 1
    print(f"Signed in as {me['name']}. Sessions on this machine: {len(daemon.scan_sessions())}")
    daemon.install_sigterm()
    try:
        daemon.serve(tap, interval=args.interval)
    except KeyboardInterrupt:
        print("stopped")
    return 0

def installed_version() -> str:
    """The installed tap-mcp version, or "unknown" when the package metadata is missing,
    for example when the client runs from a source checkout without pip install."""
    try:
        return importlib.metadata.version("tap-mcp")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def main() -> None:
    p = argparse.ArgumentParser(prog="tap")
    p.add_argument("--version", action="version", version=f"%(prog)s {installed_version()}")
    sub = p.add_subparsers(dest="cmd", required=True)

    for name, fn, help_ in (
        ("login", cmd_login, "log in and create an agent token for this machine"),
        ("register", cmd_register, "create an account, then log in"),
    ):
        s = sub.add_parser(name, help=help_)
        s.add_argument("url")
        s.add_argument("--email")
        if name == "register":
            s.add_argument("--name")
        if name == "login":
            s.add_argument("--token", help="agent token from the panel's Agents page (for servers with SSO only)")
        s.add_argument("--agent-name", default=Path.home().name + "-cli")
        s.set_defaults(fn=fn)

    sub.add_parser("whoami").set_defaults(fn=cmd_whoami)
    sub.add_parser("logout", help="remove the saved token from this machine").set_defaults(fn=cmd_logout)
    d = sub.add_parser("daemon", help="answer teammates' questions from sessions you shared (you approve each answer)")
    d.add_argument("--interval", type=float, default=4.0, help="seconds between checks")
    d.set_defaults(fn=cmd_daemon)

    for name, fn, help_ in (
        ("install", cmd_install, "add the MCP server and /tap-publish to Claude Code (asks first)"),
        ("uninstall", cmd_uninstall, "undo `tap install`"),
    ):
        s = sub.add_parser(name, help=help_)
        s.add_argument("--scope", choices=["local", "project", "user"], default="local",
                       help="local (default): this project only; user: all projects")
        s.add_argument("-y", "--yes", action="store_true", help="don't ask for confirmation")
        if name == "install":
            s.add_argument("--dry-run", action="store_true", help="print what would happen and exit")
        s.set_defaults(fn=fn)

    args = p.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
