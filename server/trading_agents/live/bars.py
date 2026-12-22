"""Closed bars for the desk: a book of bars per series, Binance's REST klines and its kline sockets.

A series is keyed (symbol, interval, market), market being 'spot' or 'perp'. Rows are BAR_COLUMNS
(lab/types.py). Only closed bars exist here: a bar still open is never stored, so no strategy can decide
on one. The socket tells the desk that a bar closed; REST fills what the socket missed. All of it is
public market data without a key. Everything that touches the network is injectable.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import threading
import time
import urllib.parse
import urllib.request
from typing import Any, Awaitable, Callable, Iterable

import numpy as np

from ..feed import _websockets_connect, backoff
from .cadence import INTERVALS, next_close

log = logging.getLogger(__name__)

Key = tuple[str, str, str]
WIDTH = 7
SPOT_REST = 'https://data-api.binance.vision/api/v3/klines'          # the market-data-only host
PERP_REST = 'https://fapi.binance.com/fapi/v1/klines'
FUNDING_REST = 'https://fapi.binance.com/fapi/v1/fundingRate'
STREAMS = {'spot': 'wss://stream.binance.com:9443/stream?streams=',
           'perp': 'wss://fstream.binance.com/market/stream?streams='}
PAGE = 1000                    # rows asked for per request (spot's maximum)
MAX_PAGES = 500
STREAMS_PER_SOCKET = 200       # Binance allows 1024 spot and 200 futures streams on one connection
STALE_AFTER = 60.0             # an open bar updates every second or two; this much silence is a dead socket
_SYMBOL = re.compile(r'^[A-Z0-9]{2,30}$')


class BarError(Exception):
    """The exchange could not be reached, or answered with something that is not a bar."""


def _row(t, o, h, l, c, v, taker) -> list[float]:
    row = [int(t), *(float(x) for x in (o, h, l, c, v, taker))]
    if not all(math.isfinite(x) for x in row) or min(row[1:5]) <= 0 or min(row[5:]) < 0:
        raise ValueError(f'not a bar: {row}')
    return row


class BarBook:
    """Closed bars per series, oldest first. Safe to read from a worker thread while the loop adds."""

    def __init__(self):
        self._rows: dict[Key, np.ndarray] = {}
        self._tail: dict[Key, list[list[float]]] = {}
        self._lock = threading.RLock()

    def __contains__(self, key: Key) -> bool:
        return key in self._rows

    def seed(self, key: Key, rows: np.ndarray) -> None:
        with self._lock:
            self._rows[key] = np.asarray(rows, dtype=float).reshape(-1, WIDTH)
            self._tail[key] = []

    def drop(self, key: Key) -> None:
        with self._lock:
            self._rows.pop(key, None)
            self._tail.pop(key, None)

    def _last_open(self, key: Key) -> float | None:
        if self._tail[key]:
            return self._tail[key][-1][0]
        return float(self._rows[key][-1, 0]) if len(self._rows[key]) else None

    def through(self, key: Key) -> int | None:
        """When the newest bar closed, in ms; None with no bars."""
        with self._lock:
            t = self._last_open(key)
        return None if t is None else next_close(t, key[1])

    def add(self, key: Key, row: list[float]) -> str:
        """'added' when `row` is the next bar, 'old' when it is known, 'gap' (and not kept) when bars are missing."""
        with self._lock:
            through = self.through(key)
            if through is not None and row[0] < through:
                return 'old'
            if through is None or row[0] > through:
                return 'gap'
            self._tail[key].append([float(x) for x in row])
            return 'added'

    def extend(self, key: Key, rows: np.ndarray) -> int:
        """Append the exchange's own answer. It may skip bars that never traded. Returns how many were new."""
        with self._lock:
            last = self._last_open(key)
            new = [r for r in np.asarray(rows, dtype=float).reshape(-1, WIDTH).tolist() if last is None or r[0] > last]
            self._tail[key] += new
            return len(new)

    def array(self, key: Key, upto: float | None = None) -> np.ndarray:
        """The bars that closed at or before `upto` (all of them by default)."""
        with self._lock:
            if self._tail[key]:
                self._rows[key] = np.concatenate([self._rows[key], np.array(self._tail[key])])
                self._tail[key] = []
            a = self._rows[key]
        if upto is None:
            return a
        n = int(np.searchsorted(a[:, 0], upto))
        while n and next_close(a[n - 1, 0], key[1]) > upto:
            n -= 1
        return a[:n]


def http_get(url: str, timeout: float = 20.0) -> Any:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.load(r)


class BinanceRest:
    """Closed klines and funding prints from Binance's public REST API. Blocking: call it from a thread."""

    def __init__(self, get: Callable[[str], Any] = http_get, page: int = PAGE):
        self.get, self.page = get, page

    def _ask(self, base: str, **query: Any) -> list:
        url = base + '?' + urllib.parse.urlencode(query)
        try:
            out = self.get(url)
        except Exception as e:  # noqa: BLE001 - any failure means these bars are not known yet
            raise BarError(f'{base}: {type(e).__name__}: {e}') from e
        if not isinstance(out, list):
            raise BarError(f'{base}: expected a list')
        return out

    def klines(self, key: Key, start_ms: float, now: float | None = None) -> np.ndarray:
        """Every bar that opened at or after `start_ms` and has closed by `now`."""
        symbol, interval, market = key
        now = time.time() * 1000 if now is None else now
        base = PERP_REST if market == 'perp' else SPOT_REST
        rows: list[list[float]] = []
        start = int(start_ms)
        for _ in range(MAX_PAGES):
            page = self._ask(base, symbol=symbol, interval=interval, startTime=start, limit=self.page)
            try:
                got = [_row(k[0], k[1], k[2], k[3], k[4], k[5], k[9]) for k in page]
            except (ValueError, TypeError, IndexError) as e:
                raise BarError(f'{base}: {symbol} {interval}: {e}') from e
            got = [r for r in got if r[0] >= start]
            if not got:
                break
            if any(b[0] <= a[0] for a, b in zip(got, got[1:])):
                raise BarError(f'{base}: {symbol} {interval}: bars out of order')
            rows += [r for r in got if next_close(r[0], interval) <= now]
            start = next_close(got[-1][0], interval)
            if len(page) < self.page or start > now:
                break
        return np.array(rows, dtype=float).reshape(-1, WIDTH)

    def funding(self, symbol: str, start_ms: float, now: float | None = None) -> np.ndarray:
        """Funding prints (t_ms, rate) at or after `start_ms`, up to `now`."""
        now = time.time() * 1000 if now is None else now
        rows: list[list[float]] = []
        start = int(start_ms)
        for _ in range(MAX_PAGES):
            page = self._ask(FUNDING_REST, symbol=symbol, startTime=start, limit=self.page)
            try:
                got = [[int(p['fundingTime']), float(p['fundingRate'])] for p in page]
            except (ValueError, TypeError, KeyError) as e:
                raise BarError(f'{FUNDING_REST}: {symbol}: {e}') from e
            if any(not math.isfinite(r) for _, r in got):
                raise BarError(f'{FUNDING_REST}: {symbol}: a rate is not a number')
            got = sorted(p for p in got if start <= p[0] <= now)
            if not got:
                break
            rows += got
            start = got[-1][0] + 1
            if len(page) < self.page:
                break
        return np.array(rows, dtype=float).reshape(-1, 2)


def parse_closed(text: str | bytes, market: str) -> tuple[Key, list[float]] | None:
    """A combined-stream kline message as (series, row) once its bar has closed; None for anything else."""
    try:
        k = json.loads(text)['data']['k']
        if k['x'] is not True:
            return None
        symbol, interval = str(k['s']), str(k['i'])
        row = _row(k['t'], k['o'], k['h'], k['l'], k['c'], k['v'], k['V'])
    except (ValueError, TypeError, KeyError):
        return None
    if not _SYMBOL.match(symbol) or interval not in INTERVALS:
        return None
    return (symbol, interval, market), row


def stream_url(market: str, keys: Iterable[Key]) -> str:
    return STREAMS[market] + '/'.join(f'{s.lower()}@kline_{i}' for s, i in dict.fromkeys((k[0], k[1]) for k in keys))


class KlineSocket:
    """One market's kline streams on one connection, reconnecting with the feed's backoff.

    `on_connect()` is called after every connection, so the desk can ask REST for what closed while there was
    none; `on_bar(key, row)` for every bar that closes. Both run on the event loop and must not block.
    """

    def __init__(self, market: str, keys: Iterable[Key], on_bar: Callable[[Key, list[float]], Any],
                 on_connect: Callable[[], Any], connect: Callable[[str], Any] = _websockets_connect,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep, stale_after: float = STALE_AFTER):
        self.market, self.keys = market, frozenset(keys)
        self.url = stream_url(market, sorted(self.keys))
        self.on_bar, self.on_connect = on_bar, on_connect
        self.connect, self.sleep, self.stale_after = connect, sleep, stale_after

    async def run(self) -> None:
        attempt = 0
        while True:
            try:
                async with self.connect(self.url) as socket:
                    self.on_connect()
                    while True:
                        text = await asyncio.wait_for(socket.recv(), self.stale_after)
                        attempt = 0
                        got = parse_closed(text, self.market)
                        if got is not None and got[0] in self.keys:
                            self.on_bar(*got)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - any failure is a reconnect
                log.warning('desk: %s kline socket: %s: %s', self.market, type(e).__name__, e)
            await self.sleep(backoff(attempt))
            attempt += 1
