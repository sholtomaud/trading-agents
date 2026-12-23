"""`ctx.markets`: reads prices for the leaderboards and pushes the boards on /ws/markets. Display only: nothing
here reaches a mark, a rank or a trade.

Two keyless sources. Binance's all-market stream carries every pair about once a second, tokenised shares
included; the feed (feed.py) subscribes to it only while someone is watching, because it is large.
CoinGecko's public lists fill in the longer changes, more shares and funds, and the crypto sectors; each is
read every minute or two while someone watches and every few minutes otherwise.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from typing import Any, Awaitable, Callable

from ..models import MarketsMessage
from . import coingecko as CG
from .boards import LIVE_FOR, Boards, fund_row

log = logging.getLogger(__name__)

INTERVAL = 2.0              # seconds between messages at most
KEEPALIVE = 15.0            # and at least
GAP = 20.0                  # seconds between CoinGecko requests while someone watches (3 a minute)
IDLE_GAP = 75.0             # and while nobody does
BACKOFF = (60.0, 600.0)     # after a refusal: from, up to
LINGER = 60.0               # keep the all-market stream this long after the last viewer leaves
FUND_SECONDS = 60.0
POLL_LATE = dt.timedelta(minutes=10)    # one refused request is not an outage; this long without data is


class MarketService:
    def __init__(self, ctx: Any, clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc),
                 monotonic: Callable[[], float] = time.monotonic, fetch: Callable[[str], Any] = CG.fetch,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        self.ctx, self.clock, self.monotonic, self.fetch, self.sleep = ctx, clock, monotonic, fetch, sleep
        self.boards, self.linger = Boards(), LINGER
        self._subs: set[asyncio.Queue[str]] = set()
        self._left: float | None = None                 # when the last viewer left
        self._live_at: dt.datetime | None = None
        self._polled_at: dt.datetime | None = None
        self._refused = False
        self._ours: dict[str, Any] | None = None
        self._dirty = True

    @property
    def enabled(self) -> bool:
        return self.ctx.settings.markets_on

    @property
    def subscriber_count(self) -> int:
        return len(self._subs)

    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(1)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self._subs.discard(q)
        if not self._subs:
            self._left = self.monotonic()

    def wants_live(self) -> bool:
        """Whether the feed should carry the whole market now."""
        if not self.enabled:
            return False
        return bool(self._subs) or (self._left is not None and self.monotonic() - self._left < self.linger)

    # -- inputs

    def on_live(self, ticks: list[Any]) -> None:
        self.boards.live(ticks)
        self._live_at, self._dirty = self.clock(), True

    async def run_poll(self) -> None:
        """Read the four lists in turn, forever."""
        lists = ((CG.STOCKS, self.boards.stocks), (CG.FUNDS, self.boards.stocks), (CG.COINS, self.boards.coins),
                 (CG.CATEGORIES, self.boards.categories))
        at, refusals = 0, 0
        while True:
            path, take = lists[at % len(lists)]
            try:
                rows = await asyncio.to_thread(self.fetch, path)
            except CG.Refused as e:
                self._refused, self._dirty = True, True
                wait = min(BACKOFF[0] * 2 ** refusals, BACKOFF[1])
                at, refusals = at + 1, min(refusals + 1, 8)     # the next list, so one is never starved
                log.warning('market lists: %s; trying again in %.0f s', e, wait)
                await self.sleep(wait)
                continue
            take(rows, self.clock())
            self._polled_at, self._refused, self._dirty = self.clock(), False, True
            at, refusals = at + 1, 0
            # The first round is read at the watched pace, so the boards fill within a minute of starting.
            await self.sleep(GAP if self._subs or at < len(lists) else IDLE_GAP)

    def read_fund(self) -> None:
        """The fund's daily paper equity, each floor held at its capital until its first day."""
        floors = list(self.ctx.fund.book().floors.values())
        days = sorted({d for f in floors for d in f.dates})
        held = {f.id: dict(f.equity) for f in floors}
        now = {f.id: f.capital for f in floors}
        equity = []
        for d in days:
            now.update({k: v[d] for k, v in held.items() if d in v})
            equity.append((d, sum(now.values())))
        self._ours = fund_row(equity)

    async def run_fund(self) -> None:
        while True:
            try:
                await asyncio.to_thread(self.read_fund)
                self._dirty = True
            except Exception:  # noqa: BLE001 - the market boards do not need the fund's line
                log.exception('market boards: could not read the fund')
            await asyncio.sleep(FUND_SECONDS)

    # -- output

    def _sources(self, now: dt.datetime) -> list[dict[str, Any]]:
        live = self._live_at is not None and now - self._live_at <= LIVE_FOR
        recent = self._polled_at is not None and now - self._polled_at <= POLL_LATE
        polled = 'ok' if recent else 'down' if self._refused or self._polled_at else 'waiting'
        return [dict(name='Binance', state='ok' if live and self.ctx.feed != 'down' else 'down' if self._live_at else 'waiting',
                     at=self._live_at, delay='live'),
                dict(name='CoinGecko', state=polled, at=self._polled_at, delay='a minute or two behind')]

    def message(self) -> MarketsMessage:
        now, b = self.clock(), self.boards
        return MarketsMessage.model_validate(dict(
            ts=now, enabled=self.enabled, sources=self._sources(now) if self.enabled else [], movers=b.movers(now),
            sectors=b.sectors(now), regions=b.regions(now), funds=b.funds(now, self._ours) if self.enabled else [],
            pulse=b.pulse(now)))

    def broadcast(self) -> None:
        self._dirty = False
        if not self._subs:
            return
        text = self.message().model_dump_json()
        for q in self._subs:
            if q.full():
                q.get_nowait()
            q.put_nowait(text)

    async def run(self) -> None:
        sent = time.monotonic()
        while True:
            if self._dirty or time.monotonic() - sent >= KEEPALIVE:
                try:
                    self.broadcast()
                except Exception:  # noqa: BLE001 - one bad message must not stop the stream
                    log.exception('market boards: could not send')
                sent = time.monotonic()
            await asyncio.sleep(INTERVAL)


async def run_markets(ctx: Any) -> None:
    """A `background` task for create_app; returns at once when [markets] is off."""
    if ctx.markets.enabled:
        await asyncio.gather(ctx.markets.run(), ctx.markets.run_poll(), ctx.markets.run_fund())
