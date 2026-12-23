"""The desk: every strategy decided when its own rules say, as the market trades (docs/schema-v0.md, "The desk").

A strategy decides at the close of its own bars: every hour, every 4 hours, every day, or whatever its
interval is. The desk (`ctx.desk`) keeps each series of closed bars current from Binance's kline sockets,
fills anything the sockets missed from REST before anyone decides on it, and runs a strategy
(live/engines.py) as soon as the bars it reads have closed. Paper only: a trade is filled at the close it
was decided on, with full costs, and nothing is ever sent to an exchange.

Trades go into <data dir>/desk.sqlite3 when they are first seen and into the event log once. What was
recorded does not change afterwards; a restart repeats nothing, and trades that fell while the server was
off are recorded late, at the time of their close. The first time a strategy is seen, trades from before
that day are recorded without events.

The daily replay on the archive (refresh.py, pool.py) stays the official record: marks, ranks and the
traders' weights come from there.
"""
from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import json
import logging
import os
import sqlite3
import threading
import time
from typing import Any, Callable

import numpy as np

from .. import trials as T
from ..feed import backoff
from ..models import Event
from . import cadence
from .bars import STREAMS_PER_SOCKET, BarBook, BarError, BinanceRest, Key, KlineSocket
from .engines import Decider, View, decider

log = logging.getLogger(__name__)

DAY_MS = 86_400_000
GRACE_MS = 5_000               # a bar this late is asked for over REST instead of waiting for the socket
LATE_MS = 120_000              # a decision this overdue is shown as late
SYNC_SECONDS = 60.0            # how often the pool is asked for new strategies
RETRY_CAP = 300.0
HOLE_DAYS = 35                 # the archive may lack a recent day it will publish later; REST fills from there
FUNDING_LEAD_DAYS = 31
TRADES_SHOWN = 50
MIDNIGHTS = 3                  # daily closes back that a strategy's equity is known at, for gains since the mark
SPOT_DAYS = 3                  # spot bars kept beside a perp only to say where spot stood

SCHEMA = """
CREATE TABLE IF NOT EXISTS strategies (id TEXT PRIMARY KEY, first_seen_ms INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT, strategy_id TEXT NOT NULL, key TEXT NOT NULL, trade TEXT NOT NULL,
    entry_at TEXT NOT NULL, exit_at TEXT, entry_recorded_at TEXT NOT NULL, exit_recorded_at TEXT,
    entry_event INTEGER NOT NULL, exit_event INTEGER NOT NULL DEFAULT 0, UNIQUE (strategy_id, key));
"""

History = Callable[[Key, dt.date, dt.date], np.ndarray]


def _utc(ms: float) -> dt.datetime:
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc)


def _day(ms: float) -> dt.date:
    return _utc(ms).date()


def _ms(day: dt.date) -> int:
    return int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc).timestamp() * 1000)


class DeskStore:
    """What the desk recorded, in one SQLite file."""

    def __init__(self, path: str):
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)
        self._lock = threading.RLock()

    def close(self) -> None:
        self.db.close()

    def first_seen(self, sid: str, now_ms: int) -> int:
        with self._lock, self.db:
            self.db.execute('INSERT OR IGNORE INTO strategies (id, first_seen_ms) VALUES (?, ?)', (sid, now_ms))
            return self.db.execute('SELECT first_seen_ms FROM strategies WHERE id = ?', (sid,)).fetchone()[0]

    def known(self, sid: str) -> dict[str, bool]:
        """{trade key: whether its exit is recorded}."""
        with self._lock:
            rows = self.db.execute('SELECT key, exit_at FROM trades WHERE strategy_id = ?', (sid,)).fetchall()
        return {r['key']: r['exit_at'] is not None for r in rows}

    def open(self, sid: str, key: str, trade: dict, at: dt.datetime, now: dt.datetime, event: bool) -> None:
        with self._lock, self.db:
            self.db.execute('INSERT INTO trades (strategy_id, key, trade, entry_at, entry_recorded_at, entry_event)'
                            ' VALUES (?, ?, ?, ?, ?, ?)',
                            (sid, key, json.dumps(trade), at.isoformat(), now.isoformat(), int(event)))

    def close_trade(self, sid: str, key: str, trade: dict, at: dt.datetime, now: dt.datetime, event: bool) -> dict:
        """Add the exit to the recorded entry; the entry stays as it was recorded."""
        with self._lock, self.db:
            r = self.db.execute('SELECT trade FROM trades WHERE strategy_id = ? AND key = ?', (sid, key)).fetchone()
            kept = json.loads(r['trade'])
            kept = dict(trade, **{k: kept[k] for k in ('entry_time', 'side', 'entry_price', 'notional', 'symbol')})
            self.db.execute('UPDATE trades SET trade = ?, exit_at = ?, exit_recorded_at = ?, exit_event = ?'
                            ' WHERE strategy_id = ? AND key = ?',
                            (json.dumps(kept), at.isoformat(), now.isoformat(), int(event), sid, key))
            return kept

    def trades(self, sid: str, limit: int) -> list[dict]:
        with self._lock:
            rows = self.db.execute('SELECT * FROM trades WHERE strategy_id = ? ORDER BY entry_at DESC, id DESC LIMIT ?',
                                   (sid, limit)).fetchall()
        return [dict(json.loads(r['trade']), entry_at=r['entry_at'], exit_at=r['exit_at'],
                     recorded_at=r['exit_recorded_at'] or r['entry_recorded_at']) for r in rows]

    def count(self, sid: str) -> int:
        with self._lock:
            return self.db.execute('SELECT COUNT(*) FROM trades WHERE strategy_id = ?', (sid,)).fetchone()[0]

    def announced(self, sid: str, kind: str, time_: str) -> bool:
        """Whether the event log already has this trade from the desk (`time_` as the run document writes it)."""
        side = 'entry' if kind == 'position_opened' else 'exit'
        with self._lock:
            return self.db.execute(f"SELECT 1 FROM trades WHERE strategy_id = ? AND {side}_event = 1"
                                   f" AND json_extract(trade, '$.{side}_time') = ?", (sid, time_)).fetchone() is not None


def archive_history(settings: Any) -> History:
    """Closed bars from the public archive through the lab's cache (lab/data.py), which most rooms filled already."""
    from ..lab.data import INTERVAL_MS
    from ..lab.methods.base import Needs
    from ..lab.work import load

    def history(key: Key, start: dt.date, end: dt.date) -> np.ndarray:
        if key[1] not in INTERVAL_MS:
            return np.zeros((0, 7))
        data = dict(root=settings.data_dir, market=settings.market, history_start=start.isoformat(), end=end.isoformat(),
                    max_bytes=int(settings.cache_max_gb * 10 ** 9))
        md, missing = load(Needs(bars=(key,)), data)
        return np.zeros((0, 7)) if missing else md.bars(*key).data
    return history


class Recorded:
    """Stands in for REST on the recorded fixtures: there is nothing newer than the recording."""

    def __init__(self, settings: Any):
        self.settings = settings

    def klines(self, key: Key, start_ms: float, now: float | None = None) -> np.ndarray:
        return np.zeros((0, 7))

    def funding(self, symbol: str, start_ms: float, now: float | None = None) -> np.ndarray:
        from ..lab.methods.base import Needs
        from ..lab.work import load
        now = time.time() * 1000 if now is None else now
        md, missing = load(Needs(funding=(symbol,)), dict(root=self.settings.data_dir, market='fixtures',
                                                          history_start=_day(start_ms).isoformat(),
                                                          end=(_day(now) + dt.timedelta(days=1)).isoformat()))
        a = np.zeros((0, 2)) if missing else md.funding(symbol).data
        return a[(a[:, 0] >= start_ms) & (a[:, 0] <= now)]


class Desk:
    """See the module doc. `tick()` does one pass and is what the tests drive; `run()` repeats it when a bar
    closes, when one is overdue, and every `SYNC_SECONDS`."""

    def __init__(self, ctx: Any, rest: Any = None, history: History | None = None,
                 clock: Callable[[], float] = lambda: time.time() * 1000, sockets: bool = True,
                 socket: Callable[..., KlineSocket] = KlineSocket):
        self.ctx = ctx
        self.live = sockets
        self.rest = rest or BinanceRest()
        self.history = history or archive_history(ctx.settings)
        self.clock, self.socket = clock, socket
        self.book = BarBook()
        self.store = DeskStore(os.path.join(ctx.settings.data_dir, 'desk.sqlite3'))
        self.funding: dict[str, np.ndarray] = {}
        self.decisions = 0
        self._funding_to: dict[str, float] = {}       # funding is known for prints up to here
        self._funding_from: dict[str, int] = {}       # ... and from here
        self._deciders: dict[str, Decider] = {}
        self._rows: dict[str, dict] = {}
        self._broken: dict[str, str] = {}
        self._views: dict[str, View] = {}
        self._midnights: dict[str, dict[int, float]] = {}    # each strategy's equity at the last few midnights
        self._starts: dict[Key, dt.date] = {}         # each series' first day
        self._stale: set[Key] = set()                 # series a socket may have missed bars of
        self._retry: dict[Any, tuple[int, float]] = {}  # what REST could not give: (attempts, not before ms)
        self._synced: float | None = None
        self._wake: asyncio.Event | None = None
        self._sockets: dict[str, tuple[frozenset, list[asyncio.Task]]] = {}

    def close(self) -> None:
        self.store.close()

    # -- the sockets' callbacks (event loop)

    def on_bar(self, key: Key, row: list[float]) -> None:
        if key not in self.book:
            return
        if self.book.add(key, row) == 'gap':
            self._stale.add(key)
            self._retry.pop(key, None)
        self._poke()

    def on_connect(self, keys: frozenset) -> None:
        self._stale |= keys
        for k in keys:
            self._retry.pop(k, None)
        self._poke()

    def _poke(self) -> None:
        if self._wake is not None:
            self._wake.set()

    # -- one pass

    async def tick(self) -> None:
        now = self.clock()
        if self._synced is None or now - self._synced >= SYNC_SECONDS * 1000:
            await asyncio.to_thread(self._sync)
            self._synced = now
        await asyncio.to_thread(self._fill, now)
        for sid in sorted(self._deciders, key=lambda s: cadence.length_ms(self._deciders[s].interval)):
            view = await asyncio.to_thread(self._decide, sid, now)
            if view is not None:
                self._views[sid] = view
                self.decisions += 1
                self._announce(await asyncio.to_thread(self._record, sid, view, now))

    def _sync(self) -> None:
        """New strategies of the pool get an engine. They are frozen, so a known one never changes."""
        rows = self.ctx.fund.store_strategies()
        if not rows:
            self.ctx.fund.sync()
            rows = self.ctx.fund.store_strategies()
        for row in rows:
            sid = row['id']
            if sid in self._deciders or sid in self._broken:
                continue
            self._rows[sid] = row
            try:
                d = decider(row)
            except Exception as e:  # noqa: BLE001 - one strategy that can't run must not stop the desk
                log.exception('desk: %s can not run', sid)
                self._broken[sid] = f'{type(e).__name__}: {e}'
                continue
            for key in d.needs.bars:
                start = d.history_start()
                if key not in self._starts or start < self._starts[key]:
                    self._starts[key] = start
                    self._stale.discard(key)
                    self.book.drop(key)
            for s, i, m in d.needs.bars:                 # spot beside a perp leg, for the live price to follow
                if m == 'perp' and (s, i, 'spot') not in self._starts:
                    self._starts[s, i, 'spot'] = _day(self.clock()) - dt.timedelta(days=SPOT_DAYS)
            self._deciders[sid] = d

    def _held(self, what: Any, now: float) -> bool:
        return what in self._retry and now < self._retry[what][1]

    def _failed(self, what: Any, now: float, why: str) -> None:
        n = self._retry.get(what, (0, 0.0))[0]
        self._retry[what] = (n + 1, now + min(backoff(n) * 5, RETRY_CAP) * 1000)
        log.warning('desk: %s: %s', what, why)

    def _fill(self, now: float) -> None:
        """Load new series, and ask REST for bars the sockets did not bring."""
        for key, start in self._starts.items():
            if self._held(key, now):
                continue
            try:
                if key not in self.book:
                    self._load(key, start, now)
                    continue
                due = cadence.last_close(now - GRACE_MS, key[1])
                through = self.book.through(key)
                if key not in self._stale and through is not None and through >= due:
                    continue
                self._stale.discard(key)
                self.book.extend(key, self.rest.klines(key, _ms(start) if through is None else through, now))
                through = self.book.through(key)
                if through is None or through < due:
                    self._stale.add(key)
                    self._failed(key, now, 'the newest bar is not published yet')
                else:
                    self._retry.pop(key, None)
            except BarError as e:
                self._stale.add(key)
                self._failed(key, now, str(e))

    def _load(self, key: Key, start: dt.date, now: float) -> None:
        try:
            rows = self.history(key, start, _day(now))
        except Exception as e:  # noqa: BLE001 - the archive is a shortcut; REST has the same bars
            log.warning('desk: archive history of %s: %s: %s', key, type(e).__name__, e)
            rows = np.zeros((0, 7))
        t = rows[:, 0]
        recent = np.nonzero((np.diff(t) > cadence.length_ms(key[1])) & (t[1:] > now - HOLE_DAYS * DAY_MS))[0]
        if len(recent) and key[1] != '1M':
            rows = rows[:recent[0] + 1]
        after = cadence.next_close(rows[-1, 0], key[1]) if len(rows) else _ms(start)
        if len(rows):
            self.book.seed(key, rows)                # decide on the archive's days even if REST is down
        tail = self.rest.klines(key, after, now)
        if not len(rows):
            if not len(tail):
                raise BarError('no bars')
            self.book.seed(key, rows)
        self.book.extend(key, tail)
        self._retry.pop(key, None)

    def _fund(self, symbols: tuple[str, ...], start: dt.date, at: float, now: float) -> bool:
        """Funding prints up to `at`, or False while the exchange does not answer."""
        for s in symbols:
            first = _ms(start - dt.timedelta(days=FUNDING_LEAD_DAYS))
            if self._funding_from.get(s, first) > first:      # a new strategy reads further back
                del self.funding[s], self._funding_to[s]
            if self._funding_to.get(s, -1) >= at:
                continue
            what = ('funding', s)
            if self._held(what, now):
                return False
            have = self.funding.get(s)
            try:
                new = self.rest.funding(s, have[-1, 0] + 1 if have is not None and len(have) else first, now)
            except BarError as e:
                self._failed(what, now, str(e))
                return False
            self.funding[s] = new if have is None else np.concatenate([have, new])
            self._funding_to[s], self._funding_from[s] = at, min(first, self._funding_from.get(s, first))
            self._retry.pop(what, None)
        return True

    def _decide(self, sid: str, now: float) -> View | None:
        """The strategy's new view if a bar it decides on has closed since the last one."""
        d = self._deciders[sid]
        through = [self.book.through(k) if k in self.book else None for k in d.needs.bars]
        if any(t is None for t in through):
            return None
        at = d.due(min(through))
        last = self._views.get(sid)
        if last is not None and last.as_of >= at:
            return None
        starts = [self._deciders[s].history_start() for s in self._deciders]
        if not self._fund(d.needs.funding, min(starts), at, now):
            return None
        try:
            self._at_midnights(sid, d, at)
            return d.decide(self.book, self.funding, at)
        except Exception as e:  # noqa: BLE001 - shown on the strategy, and the others go on
            log.exception('desk: %s failed to decide', sid)
            return View(at, waiting=f'{type(e).__name__}: {e}')

    def _at_midnights(self, sid: str, d: Decider, at: int) -> None:
        """Its equity at the last daily closes up to `at`, oldest first: an engine only moves forward."""
        known, midnight = self._midnights.get(sid, {}), _ms(_day(at))
        out = {}
        for m in range(midnight - (MIDNIGHTS - 1) * DAY_MS, midnight + 1, DAY_MS):
            if m in known:
                out[m] = known[m]
            elif not known or m > max(known):
                v = d.decide(self.book, self.funding, m)
                if v.waiting is None and v.equity is not None:
                    out[m] = v.equity
        self._midnights[sid] = out

    # -- recording

    def _record(self, sid: str, view: View, now: float) -> list[tuple[dt.datetime, str, str, str]]:
        """Store trades not seen before; returns the events they make: (time, kind, strategy id, message)."""
        d, row = self._deciders[sid], self._rows[sid]
        quiet_before = _ms(_day(self.store.first_seen(sid, int(now))))
        known, now_ = self.store.known(sid), _utc(now)
        source = {t.entry_time: t for t in self.ctx.source.trades(sid)} if row['source'] == 'seed' else {}
        out = []
        for t in view.trades:
            key = f"{t['entry_time']}|{t['symbol']}|{t['side']}"
            entry = d.filled_at(t['entry_time'])
            old = source.get(t['entry_time'])
            if key not in known:
                tell = entry.timestamp() * 1000 >= quiet_before and old is None
                self.store.open(sid, key, dict(t, exit_time=None, exit_price=None, pnl=None), entry, now_, tell)
                if tell:
                    out.append((entry, 'position_opened', sid, _opened(row['name'], t)))
            if t.get('exit_time') and not known.get(key):
                exit_ = d.filled_at(t['exit_time'])
                tell = exit_.timestamp() * 1000 >= quiet_before and not (old is not None and old.exit_time)
                kept = self.store.close_trade(sid, key, t, exit_, now_, tell)
                if tell:
                    out.append((exit_, 'position_closed', sid, _closed(row['name'], kept)))
        return sorted(out)

    def _announce(self, items: list[tuple[dt.datetime, str, str, str]]) -> None:
        """To the event log and the stream. On the event loop: the hub's counter is the loop's."""
        hub, src = self.ctx.hub, self.ctx.source
        for ts, kind, sid, message in items:
            e = Event(seq=hub.next_seq(), ts=ts, kind=kind, message=message,
                      trial_id=sid if self._rows[sid]['source'] == 'seed' else None)
            try:
                with src.transaction() if hasattr(src, 'transaction') else contextlib.nullcontext():
                    src.add_event(e)
            except Exception:  # noqa: BLE001 - an event that can't be stored is still broadcast and logged
                log.exception('desk: could not store an event')
            hub.publish('event', e, seq=e.seq)

    # -- what others read (any thread)

    def positions(self, strategy_id: str | None = None) -> list[dict] | None:
        """The legs a strategy holds, [] when flat, None before its first decision; every leg with no id."""
        if strategy_id is None:
            return [leg for sid in sorted(self._views) for leg in self._legs(sid)]
        h = self.holding(strategy_id)
        return None if h is None else h[2]

    def holding(self, strategy_id: str) -> tuple[dt.datetime, float, list[dict]] | None:
        """(when it last decided, its equity then, its legs), all from one decision; None when there is none."""
        v = self._views.get(strategy_id)
        if v is None or v.waiting or v.equity is None:
            return None
        return _utc(v.as_of), v.equity, self._legs(strategy_id, v)

    def _legs(self, sid: str, v: View | None = None) -> list[dict]:
        """A view's legs, a perp's with spot at the same close: that bar may arrive after the decision."""
        v = v or self._views[sid]
        interval = self._deciders[sid].interval
        out = []
        for leg in v.legs:
            for i in {interval, *(k[1] for k in self._deciders[sid].needs.bars)}:
                key = (leg['symbol'], i, 'spot')
                if leg['market'] == 'perp' and leg['spot_ref_price'] is None and key in self.book:
                    a = self.book.array(key, v.as_of)
                    if len(a) and cadence.next_close(a[-1, 0], i) == v.as_of:
                        leg = dict(leg, spot_ref_price=float(a[-1, 4]))
            out.append(leg)
        return out

    def equity(self, strategy_id: str) -> float | None:
        v = self._views.get(strategy_id)
        return None if v is None else v.equity

    def equity_on(self, strategy_id: str, end: dt.datetime) -> float | None:
        """Its equity at the midnight `end`, or None when that is not one of the last few it decided through."""
        return self._midnights.get(strategy_id, {}).get(int(end.timestamp() * 1000))

    def trades(self, strategy_id: str, limit: int = TRADES_SHOWN) -> list[dict]:
        return self.store.trades(strategy_id, limit)

    def announced(self, trial_id: str, kind: str, time_: str) -> bool:
        return self.store.announced(trial_id, kind, time_)

    def state(self, sid: str) -> dict | None:
        row = self._rows.get(sid)
        if row is None:
            return None
        d, v = self._deciders.get(sid), self._views.get(sid)
        reason = self._broken.get(sid) or (v.waiting if v else self._loading(d))
        nxt = cadence.next_close(v.as_of, d.interval) if v else None
        return dict(id=sid, name=row['name'], floor=row['floor'], family=row['family'],
                    status='waiting' if reason else 'holding' if v.legs else 'flat', reason=reason,
                    interval=d.interval if d else None, cadence=cadence.words(d.interval) if d else None,
                    last_decision_at=_utc(v.as_of) if v else None, next_decision_at=_utc(nxt) if nxt else None,
                    late=bool(self.live_clock and nxt and self.clock() > nxt + LATE_MS), equity=v.equity if v else None,
                    waiting_for=v.waiting_for if v else None,
                    legs=self._legs(sid, v) if v and d else [], trade_count=self.store.count(sid))

    def _loading(self, d: Decider) -> str:
        late = [f'{s} {m}' for s, _, m in (k for k in d.needs.bars if k in self._retry and k not in self.book)]
        if late:
            return f"no {' or '.join(late)} prices yet"
        rates = [s for s in d.needs.funding if ('funding', s) in self._retry]
        return f"no {' or '.join(rates)} funding rates yet" if rates else 'loading its price history'

    @property
    def live_clock(self) -> bool:
        """False on recorded data, where nothing newer will come."""
        return not isinstance(self.rest, Recorded)

    def states(self) -> list[dict]:
        return [self.state(s) for s in sorted(self._rows)]

    # -- the background task

    def _watch(self) -> None:
        """One socket per market and per STREAMS_PER_SOCKET series, opened again when the series change."""
        for market in ('spot', 'perp'):
            keys = frozenset(k for k in self._starts if k[2] == market and k in self.book)
            was, tasks = self._sockets.get(market, (frozenset(), []))
            if keys == was:
                continue
            for t in tasks:
                t.cancel()
            order = sorted(keys)
            chunks = [frozenset(order[i:i + STREAMS_PER_SOCKET]) for i in range(0, len(order), STREAMS_PER_SOCKET)]
            self._sockets[market] = (keys, [asyncio.create_task(self.socket(
                market, c, on_bar=self.on_bar, on_connect=lambda c=c: self.on_connect(c)).run()) for c in chunks])

    def _wait(self) -> float:
        """Seconds until the next bar would be overdue, at most SYNC_SECONDS."""
        now = self.clock()
        due = [cadence.next_close(now - GRACE_MS, k[1]) + GRACE_MS for k in self._starts]
        due += [t for _, t in self._retry.values()]
        return min(SYNC_SECONDS, max(0.5, (min(due, default=now + SYNC_SECONDS * 1000) - now) / 1000))

    async def run(self, ctx: Any = None) -> None:
        self._wake = asyncio.Event()
        try:
            while True:
                self._wake.clear()
                try:
                    await self.tick()
                    if self.live:
                        self._watch()
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - keep trading; the error is logged
                    log.exception('desk: update failed')
                    await asyncio.sleep(5)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._wake.wait(), self._wait())
        finally:
            for _, tasks in self._sockets.values():
                for t in tasks:
                    t.cancel()


def _opened(name: str, t: dict) -> str:
    if 'exposure_after' in t:
        return f"{name} moved to {t['exposure_after']:.0%} {t['side']} {t['symbol']} at {t['entry_price']:,.2f}."
    return f"{name} opened {t['side']} {t['symbol']}, {T._money(t['notional'])} at {t['entry_price']:,.2f}."


def _closed(name: str, t: dict) -> str:
    pnl = T._money(t['pnl']) if t.get('pnl') is not None else 'n/a'
    return f"{name} closed {t['side']} {t['symbol']} at {t['exit_price']:,.2f}, P&L {pnl} after fees."


def make_desk(ctx: Any) -> Desk | None:
    """The desk `[desk] enabled` asks for. On the recorded market it decides on the recording and stops there."""
    s = ctx.settings
    if not s.desk_on:
        return None
    if s.market != 'fixtures':
        return Desk(ctx)
    end = ctx.fund.forward_end()
    return Desk(ctx, rest=Recorded(s), clock=lambda: float(_ms(end)), sockets=False)


async def run_desk(ctx: Any) -> None:
    """Background task for create_app: the desk, when there is one."""
    if ctx.desk is not None:
        await ctx.desk.run(ctx)
