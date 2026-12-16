"""The /ws stream: one sequence counter per server process, fanned out to every client.

Every broadcast message takes the next `seq`. A snapshot is per connection, so it does not
take a number of its own: it carries the seq of the last broadcast, and the next message the
client receives is that plus one. Heartbeats are broadcast too, so every client sees the same
gap-free sequence.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import time
import uuid
from typing import Any, Callable

from .models import SnapshotData, SnapshotMessage, message

QUEUE_LIMIT = 1000


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


class Hub:
    def __init__(self, start_seq: int = 0, clock: Callable[[], dt.datetime] = utcnow,
                 server_id: str | None = None):
        self.server_id = server_id or uuid.uuid4().hex
        self.seq = start_seq
        self.clock = clock
        self._subs: set[asyncio.Queue[str | None]] = set()
        self._last_sent = time.monotonic()

    @property
    def subscriber_count(self) -> int:
        return len(self._subs)

    def subscribe(self) -> asyncio.Queue[str | None]:
        q: asyncio.Queue[str | None] = asyncio.Queue(QUEUE_LIMIT)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str | None]) -> None:
        self._subs.discard(q)

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def publish(self, type_: str, data: Any) -> Any:
        """Broadcast one message to every subscriber; returns the envelope."""
        env = message(type_, self.next_seq(), self.clock(), data)
        text = env.model_dump_json()
        for q in list(self._subs):
            try:
                q.put_nowait(text)
            except asyncio.QueueFull:
                # A client this far behind resyncs from a fresh snapshot.
                self._subs.discard(q)
                _close(q)
        self._last_sent = time.monotonic()
        return env

    def snapshot(self, status: Any, trials: list[Any], events: list[Any]) -> SnapshotMessage:
        data = SnapshotData(server_id=self.server_id, status=status, trials=trials, events=events)
        return SnapshotMessage(seq=self.seq, ts=self.clock(), data=data)

    async def heartbeat_loop(self, interval: float) -> None:
        """Send a heartbeat whenever `interval` seconds pass with nothing else sent."""
        while True:
            wait = interval - (time.monotonic() - self._last_sent)
            if wait > 0:
                await asyncio.sleep(wait)
                continue
            self.publish('heartbeat', {})


def _close(q: asyncio.Queue[str | None]) -> None:
    """Tell a dropped subscriber's sender to stop: empty its queue and leave a None."""
    while not q.empty():
        q.get_nowait()
    q.put_nowait(None)
