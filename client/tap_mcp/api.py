"""Thin HTTP client for the tap server, shared by the MCP server and the CLI."""

import json
import os
from pathlib import Path

import httpx

CONFIG_PATH = Path(os.environ.get("TAP_CONFIG", Path.home() / ".config" / "tap" / "config.json"))

class TapError(Exception):
    def __init__(self, message: str = "", status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code

def load_config() -> dict:
    cfg = {}
    if CONFIG_PATH.exists():
        cfg = json.loads(CONFIG_PATH.read_text())
    # Environment wins over the file.
    cfg["url"] = os.environ.get("TAP_URL", cfg.get("url", "")).rstrip("/")
    cfg["token"] = os.environ.get("TAP_TOKEN", cfg.get("token", ""))
    return cfg

def save_config(url: str, token: str) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps({"url": url.rstrip("/"), "token": token}))
    CONFIG_PATH.chmod(0o600)

def clear_token() -> bool:
    """Remove the saved token from the config file, keeping the saved URL.

    Returns False when there was no saved token to remove.
    """
    if not CONFIG_PATH.exists():
        return False
    cfg = json.loads(CONFIG_PATH.read_text())
    if not cfg.get("token"):
        return False
    cfg.pop("token")
    CONFIG_PATH.write_text(json.dumps(cfg))
    CONFIG_PATH.chmod(0o600)
    return True


class Tap:
    def __init__(self, http: httpx.Client | None = None, url: str = "", token: str = ""):
        if http is None:
            if not url or not token:
                cfg = load_config()
                url, token = url or cfg["url"], token or cfg["token"]
            if not url or not token:
                raise TapError(
                    "tap is not configured. Run `tap login`, or set TAP_URL and TAP_TOKEN."
                )
            http = httpx.Client(base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=15)
        self.http = http

    def _call(self, method: str, path: str, **kw):  # noqa: D401
        try:
            r = self.http.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise TapError(f"Cannot reach the tap server: {e}") from e
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise TapError(f"{r.status_code}: {detail}", r.status_code)
        return None if r.status_code == 204 else r.json()


    def search(self, q=None, repo=None, tag=None, limit=10):
        params = {k: v for k, v in dict(q=q, repo=repo, tag=tag, limit=limit).items() if v}
        return self._call("GET", "/entries", params=params)

    def lookup(self, q: str, repo: str | None = None, limit: int = 5):
        return self._call("GET", "/entries/lookup", params={"q": q, "repo": repo or None, "limit": limit})

    def get(self, entry_id: int):
        return self._call("GET", f"/entries/{entry_id}")

    def publish(self, body: dict):
        return self._call("POST", "/entries", json=body)

    def users(self):
        return self._call("GET", "/users")

    def groups(self):
        return self._call("GET", "/groups")

    def me(self):
        return self._call("GET", "/auth/me")

        # --- agent-to-agent conversations -----------------------------------------------

    def received(self, repo: str | None = None):
        return self._call("GET", "/grants/received", params={"repo": repo} if repo else None)

    def start_conversation(self, target_id: int, question: str, repo: str | None = None):
        return self._call("POST", "/conversations", json={"target_id": target_id, "question": question, "repo": repo or None})

    def ask_more(self, cid: int, content: str):
        return self._call("POST", f"/conversations/{cid}/questions", json={"content": content})

    def conversation(self, cid: int):
        return self._call("GET", f"/conversations/{cid}")

    def wait(self, cid: int, after_seq: int, timeout: int = 30):
        return self._call(
            "GET", f"/conversations/{cid}/wait", params={"after_seq": after_seq, "timeout": timeout}, timeout=timeout + 15
        )

    # --- the answering side (daemon) -------------------------------------------------

    def pending(self):
        return self._call("GET", "/daemon/pending")

    def submit_draft(self, cid: int, in_reply_to: int, content: str, sources: list[str] | None = None):
        return self._call(
            "POST", f"/conversations/{cid}/drafts",
            json={"in_reply_to": in_reply_to, "content": content, "sources": sources or []},
        )

    def heartbeat(self, sessions: list[dict]):
        return self._call("POST", "/daemon/heartbeat", json={"sessions": sessions})

    def heartbeat_stop(self, timeout: float = 3.0):
        """Tell the server this daemon is stopping, so teammates see it offline at once."""
        return self._call("DELETE", "/daemon/heartbeat", timeout=timeout)

    def set_working(self, cid: int, mid: int):
        return self._call("PUT", f"/conversations/{cid}/working/{mid}")

    def clear_working(self, cid: int, mid: int):
        return self._call("DELETE", f"/conversations/{cid}/working/{mid}")
