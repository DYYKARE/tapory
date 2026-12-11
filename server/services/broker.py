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

    Session titles stay in memory and are only ever shown back to their owner.
    """

    def __init__(self) -> None:
        self._d: dict[int, dict] = {}
        self._lock = threading.Lock()

    def beat(self, user_id: int, agent_id: int | None, sessions: list[dict]) -> None:
        with self._lock:
            self._d[user_id] = {"seen": time.monotonic(), "agent_id": agent_id, "sessions": sessions}

    def online(self, user_id: int, within: float) -> bool:
        with self._lock:
            d = self._d.get(user_id)
            return bool(d and time.monotonic() - d["seen"] <= within)

    def sessions(self, user_id: int) -> list[dict]:
        with self._lock:
            return list(self._d.get(user_id, {}).get("sessions", []))

    def clear(self) -> None:
        with self._lock:
            self._d.clear()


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
