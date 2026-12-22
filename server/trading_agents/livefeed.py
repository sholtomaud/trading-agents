"""Live prices and the live-marked fund, pushed on /ws/live about once a second. Display only.

/ws carries the app's state under one gap-free sequence. Prices are different: only the latest one
matters, so they have their own socket. Every message is complete (each header symbol's price and the
fund marked to them), it has no sequence number, and a slow reader is given the newest message, never a
backlog.

Nothing here changes a mark, a rank or a trade: those come from complete archive days only
(docs/schema-v0.md). The live numbers are estimates of what the positions held at the last daily mark
have gained or lost since:

    a strategy   offset + sum of side x units x (price - ref_price)
    the fund     sum over strategies of (dollars its traders have in it) x (its gain / its marked equity)

The seed trials' positions come from floor.py; `offset` takes out what their last mark already
includes. Lab strategies' positions come from their forward replay (lab/forward.py). A strategy on the live
desk (live/desk.py) uses what it holds now and its equity there instead, so trades made since the mark
count; without the desk they are not known until Binance publishes that day. A position with no
fresh price leaves its strategy, and any floor holding money in it, without a live number.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from . import floor as FL
from .fund import FLOOR_NAMES
from .models import LiveMessage
from .risk_calls import SYMBOL

log = logging.getLogger(__name__)

INTERVAL = 1.0              # seconds between messages at most
KEEPALIVE = 15.0            # and at least, when nothing changes
BASIS_SECONDS = 10.0        # how often the positions are read again
LIVE_FOR_SECONDS = FL.LIVE_FOR_SECONDS
STRATEGIES_SHOWN = 12


@dataclass(frozen=True)
class Pos:
    symbol: str
    side: str               # 'long' | 'short'
    units: float
    ref_price: float


@dataclass
class Held:
    """One strategy at its last daily mark."""
    id: str
    name: str
    floor: str
    mark_equity: float
    dollars: float          # what the fund's traders have in it
    positions: list[Pos]
    offset: float = 0.0
    hedged: bool = False
    trades: int = 0         # opened or closed since the mark, on the live desk
    waiting_for: str | None = None      # while it holds nothing: what would open a trade
    next_decision_at: dt.datetime | None = None


@dataclass
class Basis:
    """The fund at its last daily marks: what live prices are applied to."""
    mark_date: dt.date | None
    floors: list[tuple[str, str, float]]    # (id, name, marked equity)
    strategies: list[Held] = field(default_factory=list)
    unknown: int = 0        # strategies whose open positions are not known
    unknown_floors: frozenset[str] = frozenset()    # floors with money in one of those
    hedges: list[tuple[str, Pos]] = field(default_factory=list)    # the BTC each floor's traders are short (risk_calls.py)


def _seed(trial: Any, trades: list[Any]) -> tuple[list[Pos], float, bool]:
    positions, base, _, hedged = FL._positions(trial, trades)
    if not positions or base is None:
        return [], 0.0, False
    return ([Pos(p.symbol, p.side, p.units, p.ref_price) for p in positions],
            base - float(trial.equity[-1][1]), hedged)


def _desk(ctx: Any, sid: str, day: dt.date, mark: float) -> tuple[list[Pos], float, bool] | None:
    """What the live desk says a strategy holds, once it has decided at or after the mark; else None."""
    held = ctx.desk.holding(sid) if ctx.desk is not None else None
    end = _end(day)
    if held is None or held[0] < end:
        return None
    # The desk has the month's real funding and the mark an estimate of it until Binance publishes the month.
    # That difference is not a gain since the mark, so measure from the desk's own equity at the mark.
    at_mark = getattr(ctx.desk, 'equity_on', lambda *_: None)(sid, end)
    positions = []
    for leg in held[2]:                          # the live feed is spot: a perp leg follows it from spot's close
        ref = leg['spot_ref_price'] if leg['spot_ref_price'] is not None else leg['ref_price']
        positions.append(Pos(leg['symbol'], leg['side'], leg['notional'] / ref, ref))
    return positions, held[1] - (mark if at_mark is None else at_mark), {p.side for p in positions} == {'long', 'short'}


def _end(day: dt.date) -> dt.datetime:
    return dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), dt.timezone.utc)


def _doing(ctx: Any, sid: str, day: dt.date) -> dict[str, Any]:
    """What the desk has done with a strategy since the mark, and what it waits for."""
    state = getattr(ctx.desk, 'state', lambda _: None)(sid)
    if state is None:
        return {}
    end = _end(day)
    since = [t for t in ctx.desk.trades(sid)
             if dt.datetime.fromisoformat(t['exit_at'] or t['entry_at']) > end]
    return dict(trades=len(since), waiting_for=state['waiting_for'], next_decision_at=state['next_decision_at'])


def build_basis(ctx: Any) -> Basis:
    """Read the book, the trials and the stored forward positions. Slow enough to run off the event loop."""
    book = ctx.fund.book()
    floors, out, unknown, unknown_floors, last, hedges = [], [], 0, set(), None, []
    for fl in book.floors.values():
        floors.append((fl.id, FLOOR_NAMES[fl.id], fl.equity[-1][1] if fl.equity else fl.capital))
        if not fl.dates:
            continue
        day = fl.dates[-1]
        last = day if last is None else max(last, day)
        short = book.hedge_usd(fl.id)
        if short > 0:
            if book.btc_close and book.btc_close[0] == day:
                hedges.append((fl.id, Pos(SYMBOL, 'short', short / book.btc_close[1], book.btc_close[1])))
            else:
                unknown_floors.add(fl.id)
        dollars: dict[int, float] = {}
        for tr in fl.traders:
            for s, w in tr['weights'].items():
                dollars[s] = dollars.get(s, 0.0) + tr['sleeve'][-1] * w
        for s, r in enumerate(fl.records):
            if not r.equity or fl.status[s][-1] == 'retired':
                continue
            money = dollars.get(s, 0.0)
            mark_day, mark = r.equity[-1]
            hedged, offset, positions = False, 0.0, None
            live = _desk(ctx, r.id, mark_day, float(mark))
            if live is not None:
                positions, offset, hedged = live
            elif mark_day == day:
                if r.source == 'seed':
                    trial = ctx.source.trial(r.trial_id)
                    if trial is not None:
                        positions, offset, hedged = _seed(trial, ctx.source.trades(r.trial_id))
                else:
                    f = ctx.fund.store.forward(r.id) or {}
                    if f.get('positions') is not None:
                        positions = [Pos(p['symbol'], p['side'], p['units'], p['ref_price']) for p in f['positions']]
                        hedged = {p.side for p in positions} == {'long', 'short'}
            if positions is None or mark <= 0:
                unknown += 1
                if money:
                    unknown_floors.add(fl.id)
                continue
            out.append(Held(id=r.id, name=r.name, floor=fl.id, mark_equity=float(mark), dollars=money,
                            positions=positions, offset=offset, hedged=hedged,
                            **(_doing(ctx, r.id, mark_day) if live is not None else {})))
    return Basis(last, floors, out, unknown, frozenset(unknown_floors), hedges)


def _side(p: Pos) -> int:
    return -1 if p.side == 'short' else 1


def mark(basis: Basis, prices: dict[str, float]) -> dict[str, Any]:
    """The basis marked to `prices` (fresh ones only), as LiveFund's fields."""
    gain: dict[str, float | None] = {f: (None if f in basis.unknown_floors else 0.0) for f, _, _ in basis.floors}
    for f, p in basis.hedges:
        so_far = gain[f]
        gain[f] = (None if so_far is None or p.symbol not in prices
                   else so_far + _side(p) * p.units * (prices[p.symbol] - p.ref_price))
    rows, idle = [], []
    for h in basis.strategies:
        if not h.positions:                      # flat, but what it closed since the mark still counts
            if h.offset and h.dollars and gain[h.floor] is not None:
                gain[h.floor] += h.dollars * h.offset / h.mark_equity
            idle.append(dict(id=h.id, name=h.name, floor=h.floor, fund_dollars=h.dollars, trades=h.trades,
                             fund_pnl=h.dollars * h.offset / h.mark_equity, waiting_for=h.waiting_for,
                             next_decision_at=h.next_decision_at))
            continue
        known = all(p.symbol in prices for p in h.positions)
        pnl = h.offset + sum(_side(p) * p.units * (prices[p.symbol] - p.ref_price) for p in h.positions) if known else None
        if h.dollars:
            so_far = gain[h.floor]
            gain[h.floor] = None if pnl is None or so_far is None else so_far + h.dollars * pnl / h.mark_equity
        rows.append(dict(
            id=h.id, name=h.name, floor=h.floor, hedged=h.hedged, mark_equity=h.mark_equity, fund_dollars=h.dollars,
            pnl=pnl, return_pct=None if pnl is None else pnl / h.mark_equity * 100,
            positions=[dict(symbol=p.symbol, side=p.side, units=p.units, price=prices.get(p.symbol),
                            exposure=abs(p.units * prices[p.symbol]) if p.symbol in prices else None)
                       for p in h.positions]))
    rows.sort(key=lambda r: (-r['fund_dollars'], r['hedged'], r['id']))
    idle.sort(key=lambda r: (-r['fund_dollars'], r['id']))
    floors = [dict(id=f, name=n, mark_equity=v, pnl=gain[f], equity=None if gain[f] is None else v + gain[f])
              for f, n, v in basis.floors]
    total = sum(v for _, _, v in basis.floors)
    pnl = None if any(g is None for g in gain.values()) else sum(gain.values())
    return dict(mark_date=basis.mark_date, mark_equity=total, pnl=pnl, equity=None if pnl is None else total + pnl,
                floors=floors, strategies=rows[:STRATEGIES_SHOWN], open=len(rows),
                flat=len(basis.strategies) - len(rows), unknown=basis.unknown,
                idle=idle[:STRATEGIES_SHOWN], trades=sum(h.trades for h in basis.strategies))


class LiveService:
    """`ctx.live`: keeps the latest prices and sends each /ws/live client the newest message."""

    def __init__(self, ctx: Any, feed_kind: str = 'none',
                 clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.timezone.utc),
                 interval: float = INTERVAL, keepalive: float = KEEPALIVE):
        self.ctx, self.feed_kind, self.clock = ctx, feed_kind, clock
        self.interval, self.keepalive = interval, keepalive
        self.basis: Basis | None = None
        self._prices: dict[str, tuple[float, dt.datetime]] = {}    # symbol: (price, received at)
        self._subs: set[asyncio.Queue[str]] = set()
        self._dirty = True

    @property
    def subscriber_count(self) -> int:
        return len(self._subs)

    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(1)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self._subs.discard(q)

    # -- inputs

    def on_tick(self, symbol: str, price: float) -> None:
        """Every price the feed gives (a Ticker listener), whether or not the header shows the symbol."""
        self._prices[symbol] = (price, self.clock())
        self._dirty = True

    def on_publish(self, type_: str, data: Any) -> None:
        """A Hub listener: a changed feed state is sent straight away."""
        if type_ == 'status':
            self._dirty = True

    def wanted(self) -> list[str]:
        """The symbols the strategies hold, for the feed to subscribe to."""
        b = self.basis
        return sorted({p.symbol for h in b.strategies for p in h.positions} | {p.symbol for _, p in b.hedges}) if b else []

    # -- output

    def message(self) -> LiveMessage:
        now, feed = self.clock(), self.ctx.feed
        fresh = {} if feed == 'down' else {
            s: p for s, (p, at) in self._prices.items() if (now - at).total_seconds() <= LIVE_FOR_SECONDS}
        return LiveMessage(
            ts=now, feed=feed, feed_kind=self.feed_kind, simulated=self.feed_kind == 'fake', live=bool(fresh),
            prices=self.ctx.ticker.snapshot(feed)['items'],
            fund=mark(self.basis, fresh) if self.basis is not None else None)

    def broadcast(self) -> None:
        self._dirty = False
        if not self._subs:
            return
        text = self.message().model_dump_json()
        for q in self._subs:
            if q.full():
                q.get_nowait()
            q.put_nowait(text)

    async def refresh_basis(self) -> None:
        """Read the positions again. One failed read keeps the last ones."""
        try:
            basis = await asyncio.to_thread(build_basis, self.ctx)
        except Exception:  # noqa: BLE001 - prices keep streaming; the error is logged
            log.exception('live fund: could not read the positions')
            return
        if basis != self.basis:
            self.basis, self._dirty = basis, True

    async def run(self) -> None:
        sent = time.monotonic()
        while True:
            if self._dirty or time.monotonic() - sent >= self.keepalive:
                try:
                    self.broadcast()
                except Exception:  # noqa: BLE001 - one bad message must not stop the stream
                    log.exception('live prices: could not send')
                sent = time.monotonic()
            await asyncio.sleep(self.interval)

    async def run_basis(self) -> None:
        while True:
            await self.refresh_basis()
            await asyncio.sleep(BASIS_SECONDS)


async def run_live(ctx: Any) -> None:
    """A `background` task for create_app: stream the prices and keep the positions current."""
    await asyncio.gather(ctx.live.run(), ctx.live.run_basis())
