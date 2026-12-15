"""In-process pub/sub that fans events out to server-sent-event streams and long-polls.

Per process, like the rate limiter: with several workers each would only reach its own
subscribers. Swap for Redis pub/sub before scaling out.
"""

import asyncio
import threading
import time
from collections import defaultdict
from collections.abc import Iterable


class Broker:

    def __init__(self) -> None:
        self._subs: dict[int, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = defaultdict(list)
        self._lock = threading.Lock()

    def subscribe(self, user_id: int) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        with self._lock:
            self._subs[user_id].append((asyncio.get_running_loop(), q))
        return q

    def unsubscribe(self, user_id: int, q: asyncio.Queue) -> None:
        with self._lock:
            self._subs[user_id] = [(loop, x) for loop, x in self._subs[user_id] if x is not q]
            if not self._subs[user_id]:
                del self._subs[user_id]

    def publish(self, user_ids: Iterable[int], event: dict) -> None:
        """Thread-safe; callable from sync endpoints. Slow consumers drop events (they can refetch)."""
        with self._lock:
            targets = [s for uid in set(user_ids) for s in self._subs.get(uid, [])]
        for loop, q in targets:
            def put(q=q):
                try:
                    q.put_nowait(event)
                except asyncio.QueueFull:
                    pass
            try:
                loop.call_soon_threadsafe(put)
            except RuntimeError:  # loop already closed
                pass


broker = Broker()


class DaemonRegistry:
    """Which users have a daemon running right now, and the local sessions it reported.

    Session titles stay in memory, are only ever shown back to their owner, and are held only while
    the owner's panel keeps asking for them.
    """

    def __init__(self, want_ttl: float = 45.0) -> None:
        self.want_ttl = want_ttl
        self._d: dict[int, dict] = {}
        self._want: dict[int, float] = {}  # user id -> when the owner's panel last asked for the list
        self._lock = threading.Lock()

    def _wanted(self, user_id: int) -> bool:
        t = self._want.get(user_id)
        if t is not None and time.monotonic() - t <= self.want_ttl:
            return True
        self._want.pop(user_id, None)
        if user_id in self._d:
            self._d[user_id]["sessions"] = []  # nobody asked recently: do not keep titles
        return False

    def want_sessions(self, user_id: int) -> None:
        """The owner's panel asked for the session list: ask the daemon to send it for a while."""
        with self._lock:
            self._wanted(user_id)  # drops titles left over from an earlier, expired request
            self._want[user_id] = time.monotonic()

    def wants_sessions(self, user_id: int) -> bool:
        with self._lock:
            return self._wanted(user_id)

    def beat(self, user_id: int, agent_id: int | None, sessions: list[dict]) -> None:
        with self._lock:
            # The regular beat carries no list: keep the one we have, so an open picker does not blink.
            keep = (sessions or self._d.get(user_id, {}).get("sessions", [])) if self._wanted(user_id) else []
            self._d[user_id] = {"seen": time.monotonic(), "agent_id": agent_id, "sessions": keep}

    def stop(self, user_id: int, agent_id: int | None) -> None:
        """The daemon says it is shutting down: forget it (and its titles) at once.

        An entry last written by another agent (a daemon on another machine) is left alone.
        The "panel wants sessions" mark stays, so a restarted daemon sends the list again.
        """
        with self._lock:
            d = self._d.get(user_id)
            if d is not None and d["agent_id"] == agent_id:
                del self._d[user_id]

    def online(self, user_id: int, within: float) -> bool:
        with self._lock:
            d = self._d.get(user_id)
            return bool(d and time.monotonic() - d["seen"] <= within)

    def sessions(self, user_id: int) -> list[dict]:
        with self._lock:
            if not self._wanted(user_id):
                return []
            return list(self._d.get(user_id, {}).get("sessions", []))

    def clear(self) -> None:
        with self._lock:
            self._d.clear()
            self._want.clear()


daemons = DaemonRegistry()


class WorkRegistry:
    """Which questions an owner's daemon is answering right now (in memory, like the broker).

    Purely a progress signal: it carries no content. An entry the daemon never cleared (it
    crashed mid-answer) expires by itself after `ttl` seconds.
    """

    def __init__(self, ttl: float = 360.0) -> None:
        self.ttl = ttl
        self._d: dict[tuple[int, int], float] = {}
        self._lock = threading.Lock()

    def start(self, cid: int, mid: int) -> None:
        with self._lock:
            self._d.setdefault((cid, mid), time.time())

    def done(self, cid: int, mid: int | None = None) -> None:
        with self._lock:
            for k in [k for k in self._d if k[0] == cid and (mid is None or k[1] == mid)]:
                del self._d[k]

    def active(self, cid: int) -> list[tuple[int, float]]:
        now = time.time()
        with self._lock:
            for k in [k for k, t in self._d.items() if now - t > self.ttl]:
                del self._d[k]
            return sorted((k[1], t) for k, t in self._d.items() if k[0] == cid)

    def clear(self) -> None:
        with self._lock:
            self._d.clear()


work = WorkRegistry()
