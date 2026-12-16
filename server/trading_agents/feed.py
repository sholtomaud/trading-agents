"""Live header prices: the `price` messages on /ws, and the feed state in `Status.feed`.

Display only. A feed publishes the latest 1-minute close for BTCUSDT and ETHUSDT, at most once a
second per symbol, and sets the feed state (`ok`, `lagging`, `down`). It never touches marks:
trials are marked from complete archive days only (refresh.py).

A feed is a `background` task for create_app: `feed.run(ctx)`. `[feed] kind` picks it:

- `binance`: Binance's public combined kline stream (no key), reconnecting with backoff.
- `fake`: replays recorded 5-minute closes from fixtures/market (or a given list), for tests
  and offline runs. Deterministic: the order is fixed and the wait between ticks is injectable.
- `none`: no prices.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import itertools
import json
import logging
import math
import os
import time
from typing import Any, Awaitable, Callable, Protocol

from .config import REPO_ROOT, Settings
from .models import PriceData

log = logging.getLogger(__name__)

SYMBOLS = ('BTCUSDT', 'ETHUSDT')
BINANCE_URL = 'wss://stream.binance.com:9443/stream?streams=btcusdt@kline_1m/ethusdt@kline_1m'
FIXTURES = os.path.join(REPO_ROOT, 'fixtures', 'market')
BARS_PER_DAY = 288
MIN_INTERVAL = 1.0      # seconds between prices for one symbol
LAG_AFTER = 10.0        # seconds of silence before the feed is lagging
STALE_AFTER = 60.0      # seconds of silence before reconnecting
BACKOFF_CAP = 60.0

Sleep = Callable[[float], Awaitable[None]]


class PriceFeed(Protocol):
    async def run(self, ctx: Any) -> None: ...


def backoff(attempt: int) -> float:
    """Seconds before reconnect attempt `attempt` (0-based): 1, 2, 4 ... capped at 60."""
    return min(2.0 ** min(attempt, 16), BACKOFF_CAP)


def _utc_ms(ms: float) -> dt.datetime:
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc)


def parse_kline(text: str | bytes) -> PriceData | None:
    """A combined-stream kline message as a price; None for anything else."""
    try:
        msg = json.loads(text)
        k = msg['data']['k']
        symbol, close, start = str(k['s']), float(k['c']), int(k['t'])
    except (ValueError, TypeError, KeyError):
        return None
    if symbol not in SYMBOLS or not math.isfinite(close) or close <= 0:
        return None
    return PriceData(symbol=symbol, t=_utc_ms(start), close=close)


class Throttle:
    """Allows one message per key every `interval` seconds of `monotonic` time."""

    def __init__(self, interval: float = MIN_INTERVAL, monotonic: Callable[[], float] = time.monotonic):
        self.interval, self.monotonic = interval, monotonic
        self._last: dict[str, float] = {}

    def allow(self, key: str) -> bool:
        now = self.monotonic()
        last = self._last.get(key)
        if last is not None and now - last < self.interval:
            return False
        self._last[key] = now
        return True


def _websockets_connect(url: str) -> Any:
    import websockets  # imported here so a server without a feed never loads it

    return websockets.connect(url, open_timeout=20, ping_interval=20, ping_timeout=20)


class BinanceFeed:
    """Binance's public 1-minute kline stream for BTCUSDT and ETHUSDT.

    `connect(url)` returns an async context manager with `recv()` (websockets' client by default).
    Silence for `lag_after` seconds is `lagging`; for `stale_after`, a reconnect. A lost or failed
    connection is `down` and retried after 1 s, 2 s, 4 s ... capped at 60 s.
    """

    def __init__(self, url: str = BINANCE_URL, connect: Callable[[str], Any] = _websockets_connect,
                 sleep: Sleep = asyncio.sleep, monotonic: Callable[[], float] = time.monotonic,
                 lag_after: float = LAG_AFTER, stale_after: float = STALE_AFTER):
        self.url, self.connect, self.sleep = url, connect, sleep
        self.throttle = Throttle(MIN_INTERVAL, monotonic)
        self.lag_after, self.stale_after = lag_after, stale_after

    async def run(self, ctx: Any) -> None:
        attempt = 0
        while True:
            try:
                async with self.connect(self.url) as socket:
                    attempt = await self._read(ctx, socket, attempt)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - any failure is a reconnect
                log.warning('price feed: %s: %s', type(e).__name__, e)
            ctx.set_feed('down')
            await self.sleep(backoff(attempt))
            attempt += 1

    async def _read(self, ctx: Any, socket: Any, attempt: int) -> int:
        silent = 0.0
        while True:
            try:
                text = await asyncio.wait_for(socket.recv(), self.lag_after)
            except TimeoutError:
                silent += self.lag_after
                if silent >= self.stale_after:
                    raise ConnectionError(f'no message for {silent:.0f} s') from None
                ctx.set_feed('lagging')
                continue
            silent, attempt = 0.0, 0
            ctx.set_feed('ok')
            price = parse_kline(text)
            if price is not None and self.throttle.allow(price.symbol):
                ctx.hub.publish('price', price)


class FakeFeed:
    """Publishes `prices` in order, one per symbol per `interval` seconds, cycling forever.

    For tests and offline runs: the values are recorded prices replayed, not live ones.
    """

    def __init__(self, prices: list[PriceData], interval: float = MIN_INTERVAL, sleep: Sleep = asyncio.sleep):
        if not prices:
            raise ValueError('FakeFeed needs at least one price')
        self.prices, self.interval, self.sleep = list(prices), interval, sleep

    @classmethod
    def from_fixtures(cls, directory: str = FIXTURES, **kw: Any) -> 'FakeFeed':
        """The last recorded day of 5-minute closes in fixtures/market, BTC then ETH for each bar."""
        import numpy as np

        with np.load(os.path.join(directory, 'velez_5m.npz')) as z:
            bars = {s: z[s.removesuffix('USDT').lower()][-BARS_PER_DAY:] for s in SYMBOLS}
        prices = [PriceData(symbol=s, t=_utc_ms(float(bars[s][i, 0])), close=round(float(bars[s][i, 4]), 8))
                  for i in range(BARS_PER_DAY) for s in SYMBOLS]
        return cls(prices, **kw)

    async def run(self, ctx: Any) -> None:
        ctx.set_feed('ok')
        sent: set[str] = set()
        for price in itertools.cycle(self.prices):
            if price.symbol in sent:
                await self.sleep(self.interval)
                sent.clear()
            sent.add(price.symbol)
            ctx.hub.publish('price', price)


def make_feed(settings: Settings) -> PriceFeed | None:
    """The feed `[feed] kind` names, or None."""
    if settings.feed == 'binance':
        return BinanceFeed()
    if settings.feed == 'fake':
        return FakeFeed.from_fixtures()
    return None
