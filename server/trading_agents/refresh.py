"""Bring the store up to the newest complete day in the market (work package 2).

`Refresher.refresh()` asks the market for its newest complete day. If it is newer than the store's
(or `force`), it loads the inputs, replays every candidate with the vendored engines and stores what
changed: the run document, new and revised daily marks, new and changed trades, and the events
they imply. A download that fails, or a day that is overdue, is a `data_late` event (once per
missing day) and the previous marks stay. Nothing is broadcast here: the `RefreshResult` lists
what changed, and `messages()` gives the stream messages for WP4 to publish.

A refresh is two halves. `prepare()` does the slow part (downloads and replays, seconds to
minutes) and writes nothing; `apply()` writes the store and takes event seqs from `next_seq`.
`run_forever` runs `prepare` in a worker thread and `apply` plus `on_result` on the event loop,
with no await between them, so the Hub's counter is only ever touched from the loop.
"""
from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import itertools
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from . import engines
from . import trials as T
from .market import Market, MarketData, MarketError
from .models import Event, MarkData, Trade, TradeData, Trial
from .store import Mark, Store
from .stream import utcnow

log = logging.getLogger(__name__)

INTERVAL_SECONDS = 3600.0
# The archive publishes a day's files a few hours after it ends; after this long the day is late.
LATE_AFTER = dt.timedelta(hours=6)

Engine = Callable[[MarketData, dict[str, str]], dict[str, bytes | None]]


@dataclass
class Plan:
    """What prepare() found: runs to store for `day`, a late day to report, or nothing."""
    day: dt.date | None = None
    runs: dict[str, bytes | None] | None = None
    late_day: dt.date | None = None
    error: str | None = None


@dataclass
class RefreshResult:
    data_as_of: dt.date | None = None
    refreshed: bool = False                                     # the engines ran
    marks: list[MarkData] = field(default_factory=list)          # new daily marks
    revised_marks: list[MarkData] = field(default_factory=list)  # past marks the replay changed
    trades: list[Trade] = field(default_factory=list)            # every new or changed trade
    opened: list[Trade] = field(default_factory=list)            # of those, the ones that opened
    closed: list[Trade] = field(default_factory=list)            # of those, the ones that closed
    trials: list[Trial] = field(default_factory=list)            # trials whose state changed beyond new marks
    events: list[Event] = field(default_factory=list)            # stored, numbered from next_seq
    error: str | None = None                                     # why the data is late

    @property
    def changed(self) -> bool:
        return bool(self.marks or self.revised_marks or self.trades or self.trials or self.events)

    def messages(self) -> list[tuple[str, Any]]:
        """(stream type, data) to broadcast, events first: their seqs are already taken from the Hub,
        so publishing them before anything else lets each envelope carry its event's seq."""
        return ([('event', e) for e in self.events]
                + [('mark', m) for m in self.marks]
                + [('trade', TradeData(trial_id=t.trial_id, trade=t)) for t in self.trades]
                + [('trial', t) for t in self.trials])


def _marks(run: dict[str, Any]) -> list[Mark]:
    bench = dict((d, v) for d, v in ((run.get('benchmark') or {}).get('equity') or []))
    return [Mark(dt.date.fromisoformat(d), float(v), bench.get(d)) for d, v in run.get('equity') or []]


def _midnight(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(), dt.timezone.utc)


def _estimated_prints(run: dict[str, Any] | None) -> int:
    return int(((run or {}).get('config') or {}).get('estimated_funding_prints') or 0)


class Refresher:
    def __init__(self, store: Store, market: Market, next_seq: Callable[[], int] | None = None,
                 clock: Callable[[], dt.datetime] = utcnow, interval: float = INTERVAL_SECONDS,
                 on_result: Callable[[RefreshResult], Any] | None = None, engine: Engine = engines.replay):
        self.store, self.market, self.clock = store, market, clock
        self.next_seq = next_seq
        self.interval, self.on_result, self.engine = interval, on_result, engine
        # Asked (trial id, event kind, trade time) before a trade's event is written: true when the live desk
        # (live/desk.py) logged that trade as it happened, so the replay does not say it again.
        self.already_logged: Callable[[str, str, str], bool] = lambda tid, kind, time_: False
        self._wake: asyncio.Event | None = None

    # -- one refresh -------------------------------------------------------------------------

    def refresh(self, force: bool = False) -> RefreshResult:
        """Check the market and store anything new. `force` replays the latest day even if stored."""
        return self.apply(self.prepare(force))

    def prepare(self, force: bool = False) -> Plan:
        """Download and replay if there is a newer day; writes nothing. Engine failures raise EngineError."""
        stored = self.store.data_as_of()
        missing = stored + dt.timedelta(days=1) if stored else None
        try:
            latest = self.market.latest_day()
        except MarketError as e:
            return Plan(late_day=missing or self.clock().date() - dt.timedelta(days=1), error=str(e))
        if latest is None and stored is None:
            return Plan(late_day=self.clock().date() - dt.timedelta(days=1),
                        error='no complete day published in the last few days')
        if latest is None or (stored is not None and (latest < stored or (latest == stored and not force))):
            if missing and self.clock() - _midnight(missing + dt.timedelta(days=1)) >= LATE_AFTER:
                return Plan(late_day=missing)
            return Plan()
        try:
            data = self.market.load(latest)
        except MarketError as e:
            return Plan(late_day=latest, error=str(e))
        return Plan(day=latest, runs=self.engine(data, T.candidate_files(self.store.candidate_globs)))

    def apply(self, plan: Plan) -> RefreshResult:
        """Write the plan to the store, numbering events from next_seq. Fast: call it on the event loop."""
        if self.next_seq is None:
            self.next_seq = itertools.count(self.store.max_seq() + 1).__next__
        if plan.late_day is not None:
            return self._late(plan)
        if plan.runs is None:
            return RefreshResult(data_as_of=self.store.data_as_of())
        res = RefreshResult(refreshed=True)
        raw_events: list[tuple[dt.datetime, str, str | None, str]] = []
        with self.store.transaction():
            stored = self.store.data_as_of()
            day = max(plan.day, stored) if stored else plan.day
            for tid, raw in sorted(plan.runs.items()):
                cand = self.store.candidate(tid)
                if cand is not None:
                    raw_events += self._apply_trial(tid, cand, raw, stored, day, res)
            self.store.set_meta('data_as_of', day.isoformat())
            self.store.set_meta('refreshed_at', self.clock().isoformat())
            self.store.set_meta('late_for', None)
            res.events = self._number(raw_events)
        res.data_as_of = self.store.data_as_of()
        return res

    def _apply_trial(self, tid: str, cand: dict[str, Any], raw: bytes | None, stored: dt.date | None,
                     day: dt.date, res: RefreshResult) -> list[tuple[dt.datetime, str, str | None, str]]:
        prev_raw = self.store.run_bytes(tid)
        if raw is None or raw == prev_raw:
            return []
        run, prev = json.loads(raw), (json.loads(prev_raw) if prev_raw is not None else None)
        old_trial = T.build_trial(tid, cand, prev, data_as_of=stored)
        trial = T.build_trial(tid, cand, run, data_as_of=day)
        name = trial.name
        events: list[tuple[dt.datetime, str, str | None, str]] = []
        if prev is None:
            events.append((_midnight(trial.trial_start), 'trial_started', tid,
                           f'{name} started its {trial.planned_days}-day paper trial.'))

        # Marks: new days, and past days the replay revised (carry, when a month's funding lands).
        old = {m.date: m for m in self.store.marks(tid)}
        new = _marks(run)
        added = [m for m in new if m.date not in old]
        revised = [m for m in new if m.date in old and old[m.date] != m]
        gone = sorted(set(old) - {m.date for m in new})
        self.store.put_marks(tid, added + revised)
        self.store.delete_marks(tid, gone)
        res.marks += [MarkData(trial_id=tid, date=m.date, equity=m.equity, benchmark=m.benchmark) for m in added]
        res.revised_marks += [MarkData(trial_id=tid, date=m.date, equity=m.equity, benchmark=m.benchmark)
                              for m in revised]
        closes = added[-1:] if prev is None else added  # a first import reports only its latest day
        for m in closes:
            events.append((_midnight(m.date + dt.timedelta(days=1)), 'day_closed', tid,
                           f'{name} marked {m.date.isoformat()} at {T._money(m.equity)}.'))

        # Trades: the run file's array, by index.
        before = self.store.stored_trades(tid)
        after = run.get('trades') or []
        for i, t in enumerate(after):
            if before.get(i) == t:
                continue
            self.store.put_trade(tid, i, t)
            trade = Trade(trial_id=tid, index=i, symbol=T.trade_symbol(cand, i), **t)
            res.trades.append(trade)
            if i not in before:
                res.opened.append(trade)
                if not self.already_logged(tid, 'position_opened', trade.entry_time):
                    events.append((T._ts(trade.entry_time), 'position_opened', tid,
                                   f'{name} opened {trade.side} {trade.symbol}, {T._money(trade.notional)} '
                                   f'at {trade.entry_price:,.2f}.'))
            if trade.exit_time and (i not in before or before[i].get('exit_time') != trade.exit_time):
                res.closed.append(trade)
                if not self.already_logged(tid, 'position_closed', trade.exit_time):
                    pnl = T._money(trade.pnl) if trade.pnl is not None else 'n/a'
                    events.append((T._ts(trade.exit_time), 'position_closed', tid,
                                   f'{name} closed {trade.side} {trade.symbol} at {trade.exit_price:,.2f}, '
                                   f'P&L {pnl} after fees.'))
        self.store.delete_trades_from(tid, len(after))

        was, now = _estimated_prints(prev), _estimated_prints(run)
        if prev is not None and now < was:
            days = (was - now) // 3
            left = ' Later days are still estimated.' if now else ''
            events.append((self.clock(), 'funding_published', tid,
                           f'{name}: Binance published the funding it had estimated for {days} day(s); '
                           f'past marks updated.{left}'))

        self.store.put_run(tid, raw, self.clock())
        summary_changed = (old_trial.model_dump(exclude={'equity', 'benchmark'})
                           != trial.model_dump(exclude={'equity', 'benchmark'}))
        if prev is None or revised or gone or summary_changed:
            res.trials.append(trial)
        return events

    def _late(self, plan: Plan) -> RefreshResult:
        res = RefreshResult(data_as_of=self.store.data_as_of(), error=plan.error)
        day = plan.late_day.isoformat()
        if self.store.meta('late_for') == day:
            return res  # already reported; the next hourly check stays quiet
        kept = f' Marks stay at {res.data_as_of.isoformat()}.' if res.data_as_of else ''
        why = f' ({plan.error})' if plan.error else ''
        with self.store.transaction():
            res.events = self._number([(self.clock(), 'data_late', None,
                                        f'Binance data for {day} is late{why}.{kept}')])
            self.store.set_meta('late_for', day)
        return res

    def _failed(self, why: str) -> RefreshResult:
        """An unexpected failure: one `error` event per distinct reason, marks untouched."""
        res = RefreshResult(data_as_of=self.store.data_as_of(), error=why)
        if self.store.meta('error_last') == why:
            return res
        kept = f' Marks stay at {res.data_as_of.isoformat()}.' if res.data_as_of else ''
        with self.store.transaction():
            res.events = self._number([(self.clock(), 'error', None,
                                        f'Refresh failed ({why}); retrying every hour.{kept}')])
            self.store.set_meta('error_last', why)
        return res

    def _number(self, raw: list[tuple[dt.datetime, str, str | None, str]]) -> list[Event]:
        """Order by time, trial and kind (as the stub does), number from next_seq and store."""
        out = []
        for ts, kind, tid, msg in sorted(raw, key=lambda r: (r[0], r[2] or '', r[1])):
            e = Event(seq=self.next_seq(), ts=ts, kind=kind, trial_id=tid, message=msg)
            self.store.add_event(e)
            out.append(e)
        return out

    # -- the hourly loop ---------------------------------------------------------------------

    async def run_forever(self, ctx: Any) -> None:
        """A `background` task for create_app: refresh now, then every `interval` seconds.

        Uses ctx.hub.next_seq unless next_seq was given, and sets ctx.next_refresh_at. Each result
        goes to on_result (on the event loop, straight after apply) for WP4 to broadcast.
        """
        if self.next_seq is None:
            self.next_seq = ctx.hub.next_seq
        self._wake = asyncio.Event()
        while True:
            self._wake.clear()
            try:
                plan = await asyncio.to_thread(self.prepare)
                result = self.apply(plan)
                # Before on_result, so a status it sends carries the next check.
                ctx.next_refresh_at = self.clock() + dt.timedelta(seconds=self.interval)
                if self.on_result is not None:
                    self.on_result(result)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - an engine failure must not stop the schedule
                log.exception('refresh failed')
                result = self._failed(f'{type(e).__name__}: {e}')
                if self.on_result is not None and result.events:
                    self.on_result(result)
            ctx.next_refresh_at = self.clock() + dt.timedelta(seconds=self.interval)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), self.interval)

    def wake(self) -> None:
        """Run the next check now instead of at the end of the interval. Call on the event loop."""
        if self._wake is not None:
            self._wake.set()
