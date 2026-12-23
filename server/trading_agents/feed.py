"""Live header prices: the `price` messages on /ws, and the feed state in `Status.feed`.

Display only. A feed publishes the latest 1-minute close for BTCUSDT and ETHUSDT, at most once a
second per symbol, and sets the feed state (`ok`, `lagging`, `down`). It never touches marks:
trials are marked from complete archive days only (refresh.py).

A feed is a `background` task for create_app: `feed.run(ctx)`. `[feed] kind` picks it:

- `binance`: Binance's public combined kline stream (no key), reconnecting with backoff. The same
  connection carries the 24-hour mini ticker of every `[feed] ticker_symbols` symbol, which fills the
  header ticker (ticker.py) and /ws/live (livefeed.py) and publishes nothing on /ws.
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
import re
import time
from typing import Any, Awaitable, Callable, Protocol

from .config import REPO_ROOT, Settings
from .models import PriceData

log = logging.getLogger(__name__)
_SYMBOL = re.compile(r'^[A-Z0-9]{2,30}$')

SYMBOLS = ('BTCUSDT', 'ETHUSDT')
BINANCE_STREAMS = 'wss://stream.binance.com:9443/stream?streams='
# Binance's other public endpoints for the same streams: port 443 for networks that block 9443, and
# the market-data-only host (github.com/binance/binance-spot-api-docs, web-socket-streams.md).
FALLBACK_STREAMS = ('wss://stream.binance.com:443/stream?streams=', 'wss://data-stream.binance.vision/stream?streams=')
ALL_MARKET = '!miniTicker@arr'  # every pair that changed, about once a second (markets/)
SUBSCRIBE_MAX = 200     # streams in one SUBSCRIBE request
FIXTURES = os.path.join(REPO_ROOT, 'fixtures', 'market')
BARS_PER_DAY = 288
MIN_INTERVAL = 1.0      # seconds between prices for one symbol
LAG_AFTER = 10.0        # seconds of silence before the feed is lagging
STALE_AFTER = 60.0      # seconds of silence before reconnecting
BACKOFF_CAP = 60.0

Sleep = Callable[[float], Awaitable[None]]


def binance_url(ticker_symbols) -> str:
    """The combined stream: 1-minute klines of the trials' symbols, then each ticker symbol's mini ticker."""
    streams = [f'{s.lower()}@kline_1m' for s in SYMBOLS]
    streams += [f'{s.lower()}@miniTicker' for s in dict.fromkeys(list(ticker_symbols) + list(SYMBOLS))]
    return BINANCE_STREAMS + '/'.join(streams)


BINANCE_URL = binance_url(Settings().ticker_symbols)


def fallback_urls(url: str) -> tuple[str, ...]:
    """The same streams on Binance's other public endpoints."""
    return tuple(base + url.split('?streams=', 1)[1] for base in FALLBACK_STREAMS)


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


def parse_mini_ticker(text: str | bytes) -> tuple[str, float, float, dt.datetime] | None:
    """A combined-stream 24-hour mini ticker as (symbol, last price, price 24 h ago, event time); None otherwise."""
    try:
        msg = json.loads(text)
        d = msg['data']
        if d.get('e') != '24hrMiniTicker':
            return None
        symbol, close, open_, at = str(d['s']), float(d['c']), float(d['o']), int(d['E'])
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    if not _SYMBOL.match(symbol) or not all(math.isfinite(x) and x > 0 for x in (close, open_)):
        return None
    return symbol, close, open_, _utc_ms(at)


def parse_all_mini_tickers(text: str | bytes) -> list[tuple[str, float, float, float, dt.datetime]]:
    """An all-market mini ticker message as (symbol, last price, price 24 h ago, USD traded, event time) rows;
    empty for any other message. Pairs that are not quoted in USDT carry another currency in the fourth value."""
    try:
        data = json.loads(text)['data']
    except (ValueError, TypeError, KeyError):
        return []
    out = []
    for d in data if isinstance(data, list) else []:
        try:
            row = str(d['s']), float(d['c']), float(d['o']), float(d['q']), _utc_ms(int(d['E']))
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
        if _SYMBOL.match(row[0]) and all(math.isfinite(x) for x in row[1:4]) and row[1] > 0 and row[2] > 0:
            out.append(row)
    return out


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
    connection is `down` and retried after 1 s, 2 s, 4 s ... capped at 60 s. A URL that gave no
    message is swapped for the next of `fallbacks`; one that worked is kept.

    Symbols the strategies hold (`ctx.live.wanted()`) that are not in the URL are subscribed to on
    the open socket as they appear.
    """

    def __init__(self, url: str = BINANCE_URL, connect: Callable[[str], Any] = _websockets_connect,
                 sleep: Sleep = asyncio.sleep, monotonic: Callable[[], float] = time.monotonic,
                 lag_after: float = LAG_AFTER, stale_after: float = STALE_AFTER,
                 fallbacks: tuple[str, ...] = ()):
        self.fallbacks = tuple(fallbacks)
        self.url, self.connect, self.sleep = url, connect, sleep
        self.throttle = Throttle(MIN_INTERVAL, monotonic)
        self.lag_after, self.stale_after = lag_after, stale_after

    async def run(self, ctx: Any) -> None:
        attempt = 0
        urls, at = (self.url, *self.fallbacks), 0
        while True:
            self._heard = False
            try:
                async with self.connect(urls[at]) as socket:
                    attempt = await self._read(ctx, socket, attempt)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - any failure is a reconnect
                log.warning('price feed: %s: %s', type(e).__name__, e)
            if not self._heard:
                at = (at + 1) % len(urls)
            ctx.set_feed('down')
            await self.sleep(backoff(attempt))
            attempt += 1

    async def _read(self, ctx: Any, socket: Any, attempt: int) -> int:
        silent = 0.0
        following = {s.split('@')[0].upper() for s in self.url.split('?streams=')[-1].split('/')
                     if s.endswith('@miniTicker')}
        requests, whole = itertools.count(1), False
        while True:
            try:
                text = await asyncio.wait_for(socket.recv(), self.lag_after)
            except TimeoutError:
                silent += self.lag_after
                if silent >= self.stale_after:
                    raise ConnectionError(f'no message for {silent:.0f} s') from None
                ctx.set_feed('lagging')
                continue
            silent, attempt, self._heard = 0.0, 0, True
            ctx.set_feed('ok')
            await self._follow(ctx, socket, following, requests)
            whole = await self._whole_market(ctx, socket, whole, requests)
            if whole and (ticks := parse_all_mini_tickers(text)):
                ctx.markets.on_live(ticks)
                continue
            tick = parse_mini_ticker(text)
            if tick is not None:
                if getattr(ctx, 'ticker', None) is not None:
                    ctx.ticker.update(*tick)
                continue
            price = parse_kline(text)
            if price is not None and self.throttle.allow(price.symbol):
                ctx.hub.publish('price', price)

    async def _follow(self, ctx: Any, socket: Any, following: set[str], requests: Any) -> None:
        live = getattr(ctx, 'live', None)
        new = [s for s in live.wanted() if s not in following and _SYMBOL.match(s)] if live is not None else []
        if not new:
            return
        new = new[:SUBSCRIBE_MAX]
        following.update(new)
        await socket.send(json.dumps({'method': 'SUBSCRIBE', 'params': [f'{s.lower()}@miniTicker' for s in new],
                                      'id': next(requests)}))


    async def _whole_market(self, ctx: Any, socket: Any, on: bool, requests: Any) -> bool:
        """Start or stop the all-market stream as the leaderboards are opened and closed."""
        markets = getattr(ctx, 'markets', None)
        want = markets is not None and markets.wants_live()
        if want != on:
            await socket.send(json.dumps({'method': 'SUBSCRIBE' if want else 'UNSUBSCRIBE', 'params': [ALL_MARKET],
                                          'id': next(requests)}))
        return want


class FakeFeed:
    """Publishes `prices` in order, one per symbol per `interval` seconds, cycling forever.

    For tests and offline runs: the values are recorded prices replayed, not live ones.
    """

    def __init__(self, prices: list[PriceData], interval: float = MIN_INTERVAL, sleep: Sleep = asyncio.sleep,
                 open_24h: dict[tuple[str, dt.datetime], float] | None = None):
        if not prices:
            raise ValueError('FakeFeed needs at least one price')
        self.prices, self.interval, self.sleep = list(prices), interval, sleep
        self.open_24h = dict(open_24h or {})   # (symbol, t): the recorded close 24 hours before t

    @classmethod
    def from_fixtures(cls, directory: str = FIXTURES, **kw: Any) -> 'FakeFeed':
        """The last recorded day of 5-minute closes in fixtures/market, BTC then ETH for each bar."""
        import numpy as np

        with np.load(os.path.join(directory, 'velez_5m.npz')) as z:
            two = {s: z[s.removesuffix('USDT').lower()][-2 * BARS_PER_DAY:] for s in SYMBOLS}
        bars = {s: a[-BARS_PER_DAY:] for s, a in two.items()}
        prices = [PriceData(symbol=s, t=_utc_ms(float(bars[s][i, 0])), close=round(float(bars[s][i, 4]), 8))
                  for i in range(BARS_PER_DAY) for s in SYMBOLS]
        opens = {}
        for s, a in two.items():
            if len(a) == 2 * BARS_PER_DAY:
                for i in range(BARS_PER_DAY):
                    opens[(s, _utc_ms(float(a[BARS_PER_DAY + i, 0])))] = round(float(a[i, 4]), 8)
        return cls(prices, open_24h=opens, **kw)

    async def run(self, ctx: Any) -> None:
        ctx.set_feed('ok')
        sent: set[str] = set()
        for price in itertools.cycle(self.prices):
            if price.symbol in sent:
                await self.sleep(self.interval)
                sent.clear()
            sent.add(price.symbol)
            if getattr(ctx, 'ticker', None) is not None:
                ctx.ticker.update(price.symbol, price.close, self.open_24h.get((price.symbol, price.t)), price.t)
            ctx.hub.publish('price', price)


def make_feed(settings: Settings) -> PriceFeed | None:
    """The feed `[feed] kind` names, or None."""
    if settings.feed == 'binance':
        url = binance_url(settings.ticker_symbols)
        return BinanceFeed(url=url, fallbacks=fallback_urls(url))
    if settings.feed == 'fake':
        return FakeFeed.from_fixtures()
    return None
