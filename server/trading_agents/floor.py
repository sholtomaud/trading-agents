"""The trading floor (phase 1): what each paper-trial agent is doing now, and an advisory risk manager.

Derived only from what the server already has: each trial's run document (daily marks, trades)
and the `price` messages of the live feed. Nothing here changes a trial: official marks stay daily
(docs/schema-v0.md), and every intraday number is an estimate from the latest 1-minute close.

Per engine, a position's `ref_price` is the price the agent's `base_equity` already includes it
at, so intraday equity = base_equity + sum of side x units x (price - ref_price):

- velez_gate: an open trade, units = notional / entry price, ref = entry price; base equity is
  the engine's cash, start capital + closed P&L after fees - the open trade's entry fee.
- trend: exposure_after of the last rebalance is the fraction of equity in BTC, re-based at every
  daily close; units = fraction x last mark / last close, ref = last close. The last close is the
  last rebalance price scaled by the BTC buy-and-hold benchmark between the two days.
- carry: each coin is long spot / short perp at a fixed notional; units = notional / entry spot,
  ref = entry spot, and BOTH legs are marked at the spot price (the feed has no perp price), so a
  coin's legs net to zero intraday. Funding accrues only at prints and is not estimated.

The risk manager compares gross leverage and drawdown with the `[risk]` limits and raises one
`risk_breach` event per breach and one `risk_cleared` when the value is back under CLEAR_RATIO of
the limit. It is advisory: it never trades, halts or resizes anything.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
from typing import Any, Callable

from .models import (AgentState, Breach, Event, FloorPosition, FloorPrice, FloorSnapshot, FloorTotals, LedgerRow,
                     PriceData, RiskLimits, Trade, Trial)

__all__ = ['AgentState', 'Breach', 'CLEAR_RATIO', 'Floor', 'LIVE_FOR_SECONDS', 'RiskLimits', 'RiskMonitor',
           'build_floor', 'ledger_row', 'over', 'run_floor']

log = logging.getLogger(__name__)

LIVE_FOR_SECONDS = 120    # a price older than this is not live
CLEAR_RATIO = 0.95        # a breach clears once the value is back under this share of its limit
TICK_SECONDS = 1.0        # the risk manager re-checks at most once a second after a change
IDLE_TICK_SECONDS = 30.0  # and at least this often (a price going stale changes what is live)
DAY = 86400
ADVISORY = ('Advisory only: the floor risk manager flags limits and never trades, halts or resizes '
            'anything. These are paper trials.')

Item = tuple[Trial, list[Trade]]


def _feed_symbol(symbol: str) -> str:
    return symbol if symbol.endswith('USDT') else f'{symbol}USDT'


def bar_seconds(engine: str, bar: str | None) -> int:
    """How often the engine decides: velez_gate at each bar close, trend and carry once a day."""
    if engine == 'velez_gate' and bar:
        n, unit = int(bar[:-1] or 1), bar[-1]
        return n * {'m': 60, 'h': 3600, 'd': DAY}[unit]
    return DAY


def next_boundary(now: dt.datetime, seconds: int) -> dt.datetime:
    """The next UTC multiple of `seconds` strictly after `now`."""
    ts = int(now.timestamp())
    return dt.datetime.fromtimestamp((ts // seconds + 1) * seconds, dt.timezone.utc)


def _midnight(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day, dt.time(), dt.timezone.utc)


def over(value: float | None, limit: float, key: str, active: dict[str, Any]) -> bool:
    """Over the limit; a breach already active holds until the value is under CLEAR_RATIO x limit."""
    if value is None:
        return False
    return value > limit or (key in active and value > limit * CLEAR_RATIO)


# ------------------------------------------------------------------------------- positions

def _positions(trial: Trial, trades: list[Trade]) -> tuple[list[FloorPosition], float | None, str, bool]:
    """(open positions, base equity, how the base is computed, hedged)."""
    marks = trial.equity
    mark = float(marks[-1][1]) if marks else None
    if trial.status == 'waiting' or mark is None:
        return [], None, 'waiting for the first daily mark', False
    open_ = [t for t in trades if t.exit_time is None]
    if trial.engine == 'velez_gate':
        if not open_:
            return [], mark, 'last daily mark (flat)', False
        out = []
        for t in open_:
            out.append(FloorPosition(
                trial_id=trial.id, symbol=_feed_symbol(t.symbol), leg=t.side, side='short' if t.side == 'short' else 'long',
                units=t.notional / t.entry_price, entry_time=t.entry_time, entry_price=t.entry_price,
                entry_notional=t.notional, ref_price=t.entry_price, pnl_since='entry', note=None,
                price=None, exposure=None, unrealised_pnl=None))
        closed = sum(t.pnl or 0.0 for t in trades if t.exit_time is not None)
        base = trial.start_capital + closed - sum(t.fee for t in open_)
        return out, base, 'cash from the trades (start capital + closed P&L after fees - open entry fees)', False
    if trial.engine == 'trend':
        last = trades[-1] if trades else None
        frac = float((last.model_extra or {}).get('exposure_after') or 0.0) if last else 0.0
        if frac <= 0:
            return [], mark, 'last daily mark (in cash)', False
        bench = dict((d.isoformat() if isinstance(d, dt.date) else d, v)
                     for d, v in ((trial.benchmark.equity if trial.benchmark else None) or []))
        day, mark_day = last.entry_time[:10], marks[-1][0]
        mark_day = mark_day.isoformat() if isinstance(mark_day, dt.date) else mark_day
        if day in bench and mark_day in bench and bench[day]:
            ref, note = last.entry_price * bench[mark_day] / bench[day], (
                'Measured from the last daily close: the engine re-bases its BTC share of equity at every close. '
                'That close is the last rebalance price scaled by the buy-and-hold benchmark.')
        else:
            ref, note = last.entry_price, 'Measured from the last rebalance price: the last close is not in the run file.'
        units = frac * mark / ref
        pos = FloorPosition(
            trial_id=trial.id, symbol=_feed_symbol(last.symbol), leg='long', side='long', units=units,
            entry_time=last.entry_time, entry_price=last.entry_price, entry_notional=units * last.entry_price,
            ref_price=ref, pnl_since='last_close', note=note, price=None, exposure=None, unrealised_pnl=None)
        return [pos], mark, f'last daily mark, {frac:.1%} of it in BTC', False
    # carry
    out = []
    for t in open_:
        units = t.notional / t.entry_price
        for leg, side in (('long spot', 'long'), ('short perp', 'short')):
            out.append(FloorPosition(
                trial_id=trial.id, symbol=_feed_symbol(t.symbol), leg=leg, side=side, units=units,
                entry_time=t.entry_time, entry_price=t.entry_price, entry_notional=t.notional,
                ref_price=t.entry_price, pnl_since='entry',
                note='Both legs marked at the spot price (no perp price in the feed), so they net to zero.',
                price=None, exposure=None, unrealised_pnl=None))
    return out, mark, 'last daily mark (hedged legs net to zero at one price; funding only at prints)', bool(out)


def _sign(p: FloorPosition) -> float:
    return -1.0 if p.side == 'short' else 1.0


def _waiting_for(trial: Trial, state: str, every: int) -> str:
    if state == 'waiting':
        return (f'The first complete day after {trial.trial_start.isoformat()}: Binance publishes each day a few '
                'hours after it ends.')
    if trial.engine == 'velez_gate':
        bar = trial.bar or '1h'
        what = f'The next {bar} bar close to decide whether to enter or exit'
    elif trial.engine == 'trend':
        what = 'The next daily close to re-set its BTC share'
    else:
        what = 'The next daily close to mark the carry and its funding'
    return what + '; replayed once Binance publishes that day (checked hourly).'


def agent_state(trial: Trial, trades: list[Trade], prices: dict[str, float], now: dt.datetime) -> AgentState:
    positions, base, basis, hedged = _positions(trial, trades)
    state = 'waiting' if trial.status == 'waiting' or not trial.equity else ('in_position' if positions else 'flat')
    every = bar_seconds(trial.engine, trial.bar)
    marks = [float(v) for _, v in trial.equity]
    mark = marks[-1] if marks else None
    peak = max(marks) if marks else None
    gross_ref = sum(abs(p.units * p.ref_price) for p in positions)
    net_ref = sum(_sign(p) * p.units * p.ref_price for p in positions)
    eq_ref = base if base is not None else mark
    lev_ref = (gross_ref / eq_ref) if eq_ref else (0.0 if state == 'waiting' else None)
    priced = []
    for p in positions:
        px = prices.get(p.symbol)
        if px is not None:
            p = p.model_copy(update=dict(price=px, exposure=abs(p.units * px),
                                         unrealised_pnl=_sign(p) * p.units * (px - p.ref_price)))
        priced.append(p)
    all_priced = state != 'waiting' and bool(prices) and all(p.price is not None for p in priced)
    intraday = unreal = gross = net = lev = None
    if all_priced and base is not None:
        unreal = sum(p.unrealised_pnl for p in priced)
        intraday = base + unreal
        gross = sum(p.exposure for p in priced)
        net = sum(_sign(p) * p.units * p.price for p in priced)
        lev = gross / intraday if intraday > 0 else None
    now_eq = intraday if intraday is not None else mark
    dd = None
    if now_eq is not None and peak is not None:
        top = max(peak, now_eq)
        dd = 1 - now_eq / top if top > 0 else 0.0
    inputs = _midnight(trial.data_as_of) + dt.timedelta(days=1) if trial.data_as_of and state != 'waiting' else None
    return AgentState(
        trial_id=trial.id, name=trial.name, engine=trial.engine, status=trial.status, state=state,
        decision_every_seconds=every, next_decision_at=next_boundary(now, every), inputs_through=inputs,
        waiting_for=_waiting_for(trial, state, every), hedged=hedged, positions=priced,
        mark_date=trial.equity[-1][0] if trial.equity else None, mark_equity=mark, peak_equity=peak,
        base_equity=base, equity_basis=basis, gross_exposure_ref=gross_ref, net_exposure_ref=net_ref,
        leverage_ref=lev_ref, intraday_equity=intraday, unrealised_pnl=unreal, gross_exposure=gross,
        net_exposure=net, leverage=lev, drawdown=dd)


# ---------------------------------------------------------------------------------- ledger

CARRY_FUNDING_NOTE = ('Not shown: the carry marks fold funding in with the spot-perp basis move, and the run '
                      'file has no perp prices, so funding cannot be separated exactly.')


def ledger_row(trial: Trial, trades: list[Trade], a: AgentState) -> LedgerRow:
    open_ = [t for t in trades if t.exit_time is None]
    closed = [t for t in trades if t.exit_time is not None]
    equity = a.mark_equity if a.mark_equity is not None else trial.start_capital
    funding_note = CARRY_FUNDING_NOTE if trial.engine == 'carry' else None
    if a.state == 'waiting':
        deployed, cash, realised, basis = 0.0, trial.start_capital, 0.0, 'Not trading yet: all cash.'
    elif trial.engine == 'velez_gate':
        realised = round(sum(t.pnl or 0.0 for t in closed), 2)
        deployed = sum(t.notional for t in open_)
        cash = a.base_equity if open_ else equity
        basis = 'Cash is the engine\'s balance; deployed is the open notional at entry (leveraged, so it can exceed cash).'
    elif trial.engine == 'trend':
        realised = None if trades else 0.0
        deployed = sum(p.units * p.ref_price for p in a.positions)
        cash = equity - deployed
        basis = ('Deployed is the BTC share of the last mark. Rebalances are not closed trades, so no realised '
                 'P&L is separated.') if trades else 'No rebalance yet: all cash.'
    else:
        realised = round(sum(t.pnl or 0.0 for t in closed), 2)
        deployed = sum(t.notional for t in open_)
        cash = equity - deployed
        basis = 'Deployed is the spot legs at entry; the perp shorts are margined by the spot.'
    return LedgerRow(trial_id=trial.id, name=trial.name, cash_in=trial.start_capital, fees_paid=trial.fees_paid,
                     realised_pnl=realised, unrealised_pnl=a.unrealised_pnl, funding=None, funding_note=funding_note,
                     equity=equity, deployed=deployed, cash=cash, basis=basis)


def _ledger_total(rows: list[LedgerRow]) -> LedgerRow:
    known = [r.realised_pnl for r in rows if r.realised_pnl is not None]
    unreal = [r.unrealised_pnl for r in rows]
    missing = [r.name for r in rows if r.realised_pnl is None]
    basis = 'Sum of the trials.' + (f' Realised P&L leaves out {", ".join(missing)}.' if missing else '')
    return LedgerRow(trial_id=None, name='Floor', cash_in=sum(r.cash_in for r in rows),
                     fees_paid=round(sum(r.fees_paid for r in rows), 2), realised_pnl=round(sum(known), 2),
                     unrealised_pnl=sum(unreal) if rows and all(u is not None for u in unreal) else None,
                     funding=None, funding_note=(
                         'Leaves out the carry funding, which cannot be separated exactly from its marks.'
                         if any(r.funding_note for r in rows) else None), equity=sum(r.equity for r in rows),
                     deployed=sum(r.deployed for r in rows), cash=sum(r.cash for r in rows), basis=basis)


# ----------------------------------------------------------------------------------- floor

def _floor_peak(items: list[Item]) -> float:
    """Peak of the summed daily marks: each trial at its latest mark on or before each date."""
    dates = sorted({d for t, _ in items for d, _ in t.equity})
    peak = sum(t.start_capital for t, _ in items)
    for day in dates:
        total = 0.0
        for t, _ in items:
            past = [v for d, v in t.equity if d <= day]
            total += float(past[-1]) if past else t.start_capital
        peak = max(peak, total)
    return peak


def _fmt(metric: str, x: float) -> str:
    return f'{x:.2f}×' if metric == 'gross_leverage' else f'{x:.2%}'


def _breaches(agents: list[AgentState], totals: FloorTotals, limits: RiskLimits, now: dt.datetime,
              active: dict[str, dt.datetime], live: bool) -> list[Breach]:
    basis = 'intraday estimate' if live else 'from the daily marks'
    out = []

    def check(key, scope, tid, name, metric, value, limit):
        if over(value, limit, key, active):
            label = 'gross leverage' if metric == 'gross_leverage' else 'drawdown'
            msg = (f'Advisory: {name} {label} {_fmt(metric, value)} is over the {_fmt(metric, limit)} limit '
                   f'({basis}). Paper only; nothing was halted.')
            out.append(Breach(key=key, scope=scope, trial_id=tid, metric=metric, value=value, limit=limit,
                              since=active.get(key, now), message=msg))

    for a in agents:
        lev = a.leverage if a.leverage is not None else a.leverage_ref
        check(f'{a.trial_id}:gross_leverage', 'trial', a.trial_id, a.name, 'gross_leverage', lev,
              limits.max_gross_leverage)
        check(f'{a.trial_id}:drawdown', 'trial', a.trial_id, a.name, 'drawdown', a.drawdown, limits.max_trial_drawdown)
    lev = totals.leverage if totals.leverage is not None else totals.leverage_ref
    check('floor:gross_leverage', 'floor', None, 'The floor', 'gross_leverage', lev, limits.max_gross_leverage)
    check('floor:drawdown', 'floor', None, 'The floor', 'drawdown', totals.drawdown, limits.max_floor_drawdown)
    return out


def build_floor(items: list[Item], prices: dict[str, float], limits: RiskLimits, now: dt.datetime, live: bool,
                *, feed: str = 'ok', feed_kind: str = 'none', ticks: list[FloorPrice] | None = None,
                price_age: int | None = None, active: dict[str, dt.datetime] | None = None,
                data_as_of: dt.date | None = None) -> FloorSnapshot:
    """The floor from each trial and its trades; `prices` are used only when `live`."""
    use = prices if live else {}
    agents = [agent_state(t, trades, use, now) for t, trades in items]
    rows = [ledger_row(t, trades, a) for (t, trades), a in zip(items, agents)]
    mark_eq = sum(a.mark_equity if a.mark_equity is not None else t.start_capital for a, (t, _) in zip(agents, items))
    eq_ref = sum(a.base_equity if a.base_equity is not None else (a.mark_equity or t.start_capital)
                 for a, (t, _) in zip(agents, items))
    every_live = bool(agents) and live and all(a.state == 'waiting' or a.intraday_equity is not None for a in agents)

    def total(key: str) -> float | None:
        if not every_live:
            return None
        return sum(getattr(a, key) or 0.0 for a in agents)

    intraday = None
    if every_live:
        intraday = sum(a.intraday_equity if a.intraday_equity is not None else t.start_capital
                       for a, (t, _) in zip(agents, items))
    gross_ref = sum(a.gross_exposure_ref for a in agents)
    gross = total('gross_exposure')
    peak = _floor_peak(items)
    now_eq = intraday if intraday is not None else mark_eq
    worst = max((a for a in agents if a.drawdown is not None), key=lambda a: a.drawdown, default=None)
    totals = FloorTotals(
        mark_equity=mark_eq, peak_equity=peak, equity=intraday, unrealised_pnl=total('unrealised_pnl'),
        gross_exposure=gross, net_exposure=total('net_exposure'),
        leverage=gross / intraday if gross is not None and intraday else None,
        gross_exposure_ref=gross_ref, net_exposure_ref=sum(a.net_exposure_ref for a in agents),
        leverage_ref=gross_ref / eq_ref if eq_ref else None,
        drawdown=max(0.0, 1 - now_eq / max(peak, now_eq)) if peak > 0 else 0.0,
        worst_trial_id=worst.trial_id if worst else None, worst_trial_drawdown=worst.drawdown if worst else None)
    breaches = _breaches(agents, totals, limits, now, active or {}, every_live)
    return FloorSnapshot(
        as_of=now, data_as_of=data_as_of, feed=feed, feed_kind=feed_kind, simulated_prices=feed_kind == 'fake',
        live=live, live_for_seconds=LIVE_FOR_SECONDS, prices=ticks or [], price_age_seconds=price_age,
        agents=agents, totals=totals, ledger=rows + [_ledger_total(rows)], limits=limits, breaches=breaches,
        advisory=ADVISORY)


class RiskMonitor:
    """Remembers which breaches are active, so each raises one event and clears with one."""

    def __init__(self) -> None:
        self.active: dict[str, Breach] = {}

    def update(self, breaches: list[Breach], now: dt.datetime) -> tuple[list[Breach], list[Breach]]:
        current = {b.key: b for b in breaches}
        raised = [b for k, b in current.items() if k not in self.active]
        cleared = [b for k, b in self.active.items() if k not in current]
        for b in raised:
            self.active[b.key] = b
        for b in cleared:
            del self.active[b.key]
        return raised, cleared


class Floor:
    """The live floor for one server: keeps the latest prices (a Hub listener) and runs the risk manager."""

    def __init__(self, source: Any, hub: Any, limits: RiskLimits, feed_kind: str = 'none',
                 feed_state: Callable[[], str] = lambda: 'ok'):
        self.source, self.hub, self.limits = source, hub, limits
        self.feed_kind, self.feed_state = feed_kind, feed_state
        self.ticks: dict[str, FloorPrice] = {}
        self.monitor = RiskMonitor()
        self.dirty = True

    def on_publish(self, type_: str, data: Any) -> None:
        if type_ == 'price':
            p = data if isinstance(data, PriceData) else PriceData.model_validate(data)
            self.ticks[p.symbol] = FloorPrice(symbol=p.symbol, close=p.close, t=p.t, received_at=self.hub.clock())
            self.dirty = True
        elif type_ in ('mark', 'trade', 'trial', 'status'):
            self.dirty = True

    def snapshot(self) -> FloorSnapshot:
        now = self.hub.clock()
        ticks = sorted(self.ticks.values(), key=lambda p: p.symbol)
        ages = {p.symbol: max(0, int((now - p.received_at).total_seconds())) for p in ticks}
        fresh = {p.symbol: p.close for p in ticks if ages[p.symbol] <= LIVE_FOR_SECONDS}
        feed = self.feed_state()
        live = bool(fresh) and feed != 'down'
        items = [(t, self.source.trades(t.id)) for t in
                 (self.source.trial(i) for i in self.source.trial_ids()) if t is not None]
        active = {k: b.since for k, b in self.monitor.active.items()}
        return build_floor(items, fresh, self.limits, now, live, feed=feed, feed_kind=self.feed_kind, ticks=ticks,
                           price_age=max(ages.values()) if ages else None, active=active,
                           data_as_of=self.source.data_as_of())

    def tick(self) -> list[Event]:
        """Check the limits; record and broadcast an event for each breach raised or cleared."""
        self.dirty = False
        snap = self.snapshot()
        raised, cleared = self.monitor.update(snap.breaches, snap.as_of)
        names = {a.trial_id: a.name for a in snap.agents}
        out = []
        for kind, b in [('risk_breach', b) for b in raised] + [('risk_cleared', b) for b in cleared]:
            label = 'gross leverage' if b.metric == 'gross_leverage' else 'drawdown'
            name = names.get(b.trial_id, b.trial_id) if b.trial_id else 'The floor'
            msg = b.message if kind == 'risk_breach' else (
                f'Advisory: {name} {label} is back under {_fmt(b.metric, b.limit * CLEAR_RATIO)} '
                f'({CLEAR_RATIO:.0%} of its {_fmt(b.metric, b.limit)} limit). Paper only.')
            e = Event(seq=self.hub.next_seq(), ts=snap.as_of, kind=kind, trial_id=b.trial_id, message=msg)
            self._store(e)
            self.hub.publish('event', e, seq=e.seq)
            out.append(e)
        return out

    def _store(self, e: Event) -> None:
        if hasattr(self.source, 'transaction'):
            with self.source.transaction():
                self.source.add_event(e)
        else:
            self.source.add_event(e)

    async def run(self) -> None:
        idle = 0.0
        while True:
            if self.dirty or idle >= IDLE_TICK_SECONDS:
                idle = 0.0
                try:
                    self.tick()
                except Exception:  # noqa: BLE001 - the risk manager must not stop the server
                    log.exception('floor risk check failed')
            await asyncio.sleep(TICK_SECONDS)
            idle += TICK_SECONDS


async def run_floor(ctx: Any) -> None:
    """A `background` task for create_app: the floor risk manager."""
    await ctx.floor.run()
