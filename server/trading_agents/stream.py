"""The /ws stream: one sequence counter per server process, fanned out to every client.

Every broadcast message takes the next `seq`. A snapshot is per connection, so it does not
take a number of its own: it carries the seq of the last broadcast, and the next message the
client receives is that plus one. Heartbeats are broadcast too, so every client sees the same
gap-free sequence.

A seq can be reserved before its message is sent: `Refresher.apply` numbers the events it stores
with `next_seq()`, and they go out later with `publish('event', e, seq=e.seq)`, so an event's seq
is its envelope's seq. Nothing may take a seq in between (apply and the publishing run on the
event loop with no await between them). A reserved seq that is never published (an apply that
failed) is skipped by the next plain publish: clients see the gap and resync from a snapshot.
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
        self.seq = start_seq   # the last seq taken, sent or reserved
        self.sent = start_seq  # the last seq broadcast
        self.clock = clock
        self._subs: set[asyncio.Queue[str | None]] = set()
        self._last_sent = time.monotonic()
        # Called with (type, data model) after each broadcast (the trading floor watches prices).
        self.listeners: list[Callable[[str, Any], None]] = []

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
        """Reserve the next seq; publish its message with `publish(..., seq=n)`."""
        self.seq += 1
        return self.seq

    def publish(self, type_: str, data: Any, seq: int | None = None) -> Any:
        """Broadcast one message to every subscriber; returns the envelope.

        With `seq`, send under a seq reserved earlier with next_seq(), once and in order;
        without, take the next seq.
        """
        if seq is None:
            seq = self.next_seq()
        elif not self.sent < seq <= self.seq:
            raise ValueError(f'seq {seq} is not reserved and unsent (sent {self.sent}, reserved {self.seq})')
        env = message(type_, seq, self.clock(), data)
        self.sent = seq
        text = env.model_dump_json()
        for q in list(self._subs):
            try:
                q.put_nowait(text)
            except asyncio.QueueFull:
                # A client this far behind resyncs from a fresh snapshot.
                self._subs.discard(q)
                _close(q)
        self._last_sent = time.monotonic()
        for listen in list(self.listeners):
            listen(type_, env.data)
        return env

    def snapshot(self, status: Any, trials: list[Any], events: list[Any], floor: Any = None) -> SnapshotMessage:
        data = SnapshotData(server_id=self.server_id, status=status, trials=trials, events=events, floor=floor)
        return SnapshotMessage(seq=self.sent, ts=self.clock(), data=data)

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
