"""In-process fan-out of session events to WebSocket clients.

The runner publishes from its own thread/event loop, so delivery is scheduled
onto each subscriber's loop with call_soon_threadsafe. Persistence happens
before publishing (see services/runner.py), so a client that reconnects can
replay missed events from the database using `after=<sequence>`.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any, Dict, Set, Tuple

Subscriber = Tuple[asyncio.AbstractEventLoop, asyncio.Queue]


class SessionEventHub:
    def __init__(self) -> None:
        self._subs: Dict[str, Set[Subscriber]] = {}
        self._lock = threading.Lock()

    def subscribe(self, session_id: str) -> Subscriber:
        loop = asyncio.get_running_loop()
        entry: Subscriber = (loop, asyncio.Queue())
        with self._lock:
            self._subs.setdefault(session_id, set()).add(entry)
        return entry

    def unsubscribe(self, session_id: str, entry: Subscriber) -> None:
        with self._lock:
            group = self._subs.get(session_id)
            if group is not None:
                group.discard(entry)
                if not group:
                    self._subs.pop(session_id, None)

    def publish(self, session_id: str, event: Dict[str, Any]) -> None:
        with self._lock:
            targets = list(self._subs.get(session_id, ()))
        for loop, queue in targets:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, event)
            except RuntimeError:  # subscriber loop closed
                self.unsubscribe(session_id, (loop, queue))


hub = SessionEventHub()
