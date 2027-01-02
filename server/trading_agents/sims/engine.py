"""One simulation: the whole fund lived through on a synthetic market (sims/market.py), at compute speed.

It is the live fund's own code on a made-up market and a made-up clock, not a second model of it:

  lab        lab.rooms.Lab searches, culls, gates and graduates, on synthetic train, validation and test windows
             that end the day before trading starts. Each agent has one generation every `generation_days`.
  tuning     pool.FundService moves the gate settings once a day, as live.
  floors     fund.build_book ranks strategies, lets the traders pick and take risk off, and splits capital.
  money      ceo.treasury charges the costs, the owner's salary and the tax provision every day.

It is fast because a strategy is judged on a whole window at once instead of being asked at every bar: its curve
from the day it graduates is computed once, and every decision taken on a day reads that curve up to that day.

What is different from the live fund, on purpose:

  * A graduate's curve starts on the day it graduated. The live fund replays one from the end of the test window.
  * Of the three strategies the fund started from, only the funding carry takes part. The other two were fitted to the
    recorded market these days are drawn from, so they would look better here than they are.
  * The minute-bar room does not take part: there are no synthetic bars under an hour.
  * The AI budget is charged in full each month. Directives are not applied.

The fund closes at the first daily close at which it can't cover [ceo] close_reserve_months of costs (or holds
nothing). The day after is not simulated for the owner; what it would have taken to stay open is.

Day numbers: 0 is the evening before trading starts, d is the close of the d-th day.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import functools
import logging
import time
import uuid
from types import SimpleNamespace
from typing import Any, Callable

import numpy as np

from .. import fund as B
from .. import risk_calls as RC
from .. import trials as T
from ..ceo import treasury
from ..config import MINUTE_FAMILIES, Settings
from ..lab import metrics, work
from ..lab.forward import _with_capital
from ..lab.methods import carry, get as method_of, simulator
from ..lab.methods.base import CAPITAL, MarketData, Needs, parse_time
from ..lab.rooms import Lab
from ..lab.types import Costs, Window
from ..pool import FundService, _params_summary, graduate_row
from .market import DAY_MS, History, World, day_ms
from .plan import SimPlan

log = logging.getLogger(__name__)

SEED = 'carry_btc_eth'          # nothing about it was fitted ("no parameters fitted", its candidate file)
MAX_TRADES = 5000               # shown in a replay; the count is always the true one
PROGRESS_DAYS = 5


@functools.cache
def _iso_of(day: int) -> str:
    return dt.datetime.fromtimestamp(day * DAY_MS / 1000, dt.timezone.utc).date().isoformat()


def _iso_day(t_ms) -> str:
    """lab.methods.base.iso_day, remembering its answers: a run asks for the date of the same bars a few million
    times. The methods' files stay as they are, because a strategy's code hash covers them."""
    return _iso_of(int(t_ms) // DAY_MS)


def remember_dates() -> None:
    """Use `_iso_day` in the methods that ask bar by bar. For a process that only runs simulations."""
    simulator.iso_day = carry.iso_day = _iso_day


class Clock:
    def __init__(self, now: dt.datetime):
        self.now = now

    def __call__(self) -> dt.datetime:
        return self.now


class _Fund(FundService):
    """The live fund's service with an in-memory pool; the gate tuning reads `results` instead of a book."""

    def __init__(self, ctx, clock):
        super().__init__(ctx, clock)
        self.results: list[dict] = []

    def book(self):
        return SimpleNamespace(strategies=lambda: self.results)


def sim_settings(settings: Settings, plan: SimPlan, history: History, seed: int, start: dt.date, root: str) -> Settings:
    """The live settings with the lab's windows moved to the synthetic past and every database in memory."""
    test = start - dt.timedelta(days=plan.test_days)
    validation = test - dt.timedelta(days=plan.validation_days)
    train = validation - dt.timedelta(days=plan.train_days)
    lab = settings.lab
    rooms = tuple(r for r in (tuple(f for f in fams if f not in MINUTE_FAMILIES) for fams in lab.room_families) if r)
    lab = dataclasses.replace(
        lab, enabled=True, minute_rooms=0, explorer_rooms=0, room_families=rooms or type(lab)().room_families,
        agents_per_room=plan.agents_per_room, seed=seed, symbols=history.symbols, train_start=train,
        validation_start=validation, test_start=test, test_end=start, history_days=plan.warmup_days,
        generation_seconds=plan.generation_days * 86400.0)
    return dataclasses.replace(settings, lab=lab, data_dir=root, market='sim',
                               compute=dataclasses.replace(settings.compute, db=':memory:'),
                               fund=dataclasses.replace(settings.fund, db=':memory:'))


def daily_positions(family: str, ev, closes: dict[dt.date, float]) -> dict[dt.date, tuple[float, float]]:
    """(long + short, long - short) over the strategy's equity at each daily close, from its trades. `closes` are the
    daily closes of what it trades. Carry holds spot against a short of the same size: twice the size, net nothing."""
    days = [(dt.date.fromisoformat(d), float(v)) for d, v in ev.equity]
    out = {}
    if family == 'trend':                                  # each trade says what share is in the market after it
        k, share = 0, 0.0
        for d, _ in days:
            while k < len(ev.trades) and ev.trades[k]['entry_time'][:10] <= d.isoformat():
                share = float(ev.trades[k].get('exposure_after') or 0.0)
                k += 1
            out[d] = (share, share)
        return out
    if family == 'carry':
        hedged = sum(float(t['notional']) for t in ev.trades)
        return {d: (2 * hedged / v if v > 0 else 0.0, 0.0) for d, v in days}
    held = {d: 0.0 for d, _ in days}
    for t in ev.trades:                                    # one position at a time
        a, b = parse_time(t['entry_time']), parse_time(t['exit_time']) if t.get('exit_time') else float('inf')
        d = dt.date.fromisoformat(t['entry_time'][:10])
        while d in held or d < days[0][0]:
            close = day_ms(d) + DAY_MS
            if close >= b:
                break
            if close >= a and d in closes and d in held:
                side = 1 if t['side'] == 'long' else -1
                held[d] = side * float(t['notional']) * closes[d] / float(t['entry_price'])
            d += dt.timedelta(days=1)
    return {d: (abs(held[d]) / v if v > 0 else 0.0, held[d] / v if v > 0 else 0.0) for d, v in days}


def _market(world: World, needs: Needs) -> MarketData | None:
    """All the world's bars and funding a strategy needs (as lab.work.load gives them); None when one is missing."""
    bars = [world.bars(s, i, m, world.first, world.end) for s, i, m in needs.bars]
    funding = [world.funding(s, world.first, world.end) for s in needs.funding]
    return MarketData(bars, funding) if all(len(x.data) for x in bars + funding) else None


def _forward(world: World, family: str, universe, params: dict, start: dt.date, end: dt.date):
    """A frozen strategy's evaluation over [start, end), as lab.forward.replay runs it; None if there is too little."""
    method = method_of(family, tuple(universe))
    md = _market(world, method.needs(params))
    if md is None or (end - start).days < 2:
        return None
    try:
        ev = method.evaluate(params, md, Window('forward', start, end), Costs())
    except ValueError as e:
        log.warning('simulation: %s could not trade: %s', family, e)
        return None
    if family == 'velez_gate':
        ev.equity = _with_capital(ev.equity, CAPITAL)
        if ev.benchmark:
            ev.benchmark['equity'] = _with_capital(ev.benchmark['equity'], CAPITAL)
    closes = {}
    if family != 'carry':
        market = md.bars(params['symbol'], *next((i, m) for s, i, m in method.needs(params).bars if s == params['symbol'])).market
        a = world.bars(params['symbol'], '1d', market, start - dt.timedelta(days=1), end).data
        closes = {dt.datetime.fromtimestamp(x[0] / 1000, dt.timezone.utc).date(): float(x[4]) for x in a}
    return ev, daily_positions(family, ev, closes)


def _record(row: dict, ev, positions) -> B.Record:
    return B.Record(id=row['id'], name=row['name'], floor=row['floor'], family=row['family'], source=row['source'],
                    discovered_by=row['discovered_by'], symbols=row['symbols'], params=row['params'],
                    params_summary=_params_summary(row['params']), code_hash=None, frozen_on=row['forward_start'],
                    forward_start=row['forward_start'], trial_id=None, backtest={},
                    equity=[(dt.date.fromisoformat(d), float(v)) for d, v in ev.equity],
                    benchmark=ev.benchmark, trades=len(ev.trades), closes=positions)


def _seed_row(symbols, start: dt.date) -> dict | None:
    c = T.load_candidates().get(SEED)
    if c is None or not {f'{x}USDT' for x in c['coins']} <= set(symbols):
        return None
    return dict(id=SEED, name=c['name'], floor='market_neutral', family='carry', source='seed', discovered_by=None,
                params=dict(coins=sorted(c['coins']), notional_per_coin=c['notional_per_coin']),
                symbols=[f'{x}USDT' for x in c['coins']], forward_start=start)


def simulate(history: History, plan: SimPlan, settings: Settings, seed: int, start: dt.date,
             progress: Callable[..., None] | None = None) -> dict[str, Any]:
    """Run the fund for `plan.days` days on one synthetic market: {'summary', 'replay'}, both JSON. The same
    arguments always give the same answer (apart from the seconds it took)."""
    began = time.monotonic()
    root = f'sim-{uuid.uuid4().hex}'
    world = World(history, plan, seed, start)
    work.WORLDS[root] = world
    s = sim_settings(settings, plan, history, seed, start, root)
    clock = Clock(dt.datetime.combine(start, dt.time(), dt.timezone.utc))
    lab = fund = None
    try:
        lab = Lab(s, clock=clock)
        fund = _Fund(SimpleNamespace(settings=s, lab=lab, pool=None, source=None, ceo=None), clock)
        lab.setup()
        _stagger(lab, plan, clock())
        run = _live(world, plan, s, lab, fund, clock, progress)
        out = report(world, plan, s, run, lab, fund)
    finally:
        if fund is not None:
            fund.close()
        if lab is not None:
            lab.close()
        work.WORLDS.pop(root, None)
        work.clear_cache()
        world.close()
    out['summary'].update(seed=seed, seconds=round(time.monotonic() - began, 1))
    return out


def _stagger(lab: Lab, plan: SimPlan, now: dt.datetime) -> None:
    """Spread the agents' weekly generations over the week, so the lab works every day as the live one does."""
    for i, a in enumerate(lab.store.agents()):
        a.next_step_at = (now + dt.timedelta(days=i % plan.generation_days)).isoformat()
        lab.store.save(a)


def _live(world: World, plan: SimPlan, s: Settings, lab: Lab, fund: _Fund, clock: Clock, progress) -> dict:
    """Day by day: train, graduate, tune. Returns the strategies with their curves and the lab's daily counts."""
    records: list[B.Record] = []
    trades: dict[str, list[dict]] = {}
    joined: dict[str, int] = {}
    trials, graduates = [0], [0]
    known: set[str] = set()

    def join(row: dict, day: int, universe) -> None:
        got = _forward(world, row['family'], universe, row['params'], row['forward_start'], world.end)
        joined[row['id']] = day
        if got is not None:
            records.append(_record(row, *got))
            trades[row['id']] = got[0].trades

    row = _seed_row(world.history.symbols, world.start)
    if row:
        join(row, 0, world.history.symbols)
    universe = {r['id']: r['universe'] for r in lab.rooms()}
    for day in range(plan.days):
        clock.now = dt.datetime.combine(world.start + dt.timedelta(days=day), dt.time(), dt.timezone.utc)
        lab.tick()
        while lab.drain_inline():
            lab.tick()
        for g in lab.gate.graduates():
            if g['agent_id'] in known:
                continue
            known.add(g['agent_id'])
            row = dict(graduate_row(g, None), forward_start=clock.now.date())
            fund.store.add_strategy(row)
            join(row, day, universe[g['room_id']])
        today = clock.now.date()
        fund.results = [dict(source=r.source, forward=B.forward_stats([p for p in r.equity if p[0] < today], None, 0,
                                                                      s.fund.min_days)) for r in records]
        fund.tune_rooms(clock.now)
        fund.tune_gate(clock.now)
        trials.append(lab.ledger.count())
        graduates.append(len(known))
        if progress and ((day + 1) % PROGRESS_DAYS == 0 or day + 1 == plan.days):
            progress(day=day + 1, trials=trials[-1], graduates=len(known))
    return dict(records=records, trades=trades, joined=joined, trials=trials, graduates=graduates)


def _money(plan: SimPlan, s: Settings, trading: list[tuple[dt.date, float]]) -> dict:
    """NAV after every cost, when the fund closed and what would have kept it open."""
    costs = dataclasses.replace(s.costs, other_monthly=s.costs.other_monthly + s.costs.tokens_monthly_budget,
                                tokens_monthly_budget=0.0)
    calc = treasury.build(trading, trading[0][1], costs, [], s.ceo.default_reserve_months)
    nav = [v for _, v in calc.nav_series]
    level = s.ceo.close_reserve_months * costs.fixed_monthly
    closed = next((i for i, v in enumerate(nav) if i and (v < level or v <= 0)), None)
    return dict(nav=nav, closed=closed, level=level, monthly=costs.fixed_monthly,
                top_up=max(0.0, level - min(nav[1:])) if closed is not None else 0.0)


def trade(history: History, plan: SimPlan, settings: Settings, seed: int, start: dt.date, pool: list[dict],
          held: tuple[int, int]) -> dict[str, Any]:
    """One simulated fund whose strategies are already trained: `pool` (training.py) joins on day 0, nothing trains
    inside, and the traded days come from the recorded days `held` = [from, to), which the training never saw. The same
    floors, traders, risk calls and costs as `simulate`, and the same answer."""
    began = time.monotonic()
    world = World(history, plan, seed, start, held)
    records, trades = [], {}
    seeded = _seed_row(history.symbols, start)
    for row in ([dict(seeded, universe=history.symbols)] if seeded else []) + pool:
        got = _forward(world, row['family'], row['universe'], row['params'], start, world.end)
        if got is not None:
            records.append(_record(dict(row, forward_start=start), *got))
            trades[row['id']] = got[0].trades
    flat = [0] * (plan.days + 1)
    out = report(world, plan, settings, dict(records=records, trades=trades, joined={r.id: 0 for r in records},
                                             trials=flat, graduates=flat))
    out['summary'].update(seed=seed, seconds=round(time.monotonic() - began, 1))
    return out


def report(world: World, plan: SimPlan, s: Settings, run: dict, lab: Lab | None = None, fund: _Fund | None = None) -> dict:
    """The run as the pages show it. Without a `lab` nothing trained inside the run."""
    n, zero = plan.days, world.start - dt.timedelta(days=1)
    dates = [zero + dt.timedelta(days=i) for i in range(n + 1)]
    at = {d: i for i, d in enumerate(dates)}
    btc = world.bars('BTCUSDT', '1h', 'spot', zero, world.end).data[:, 4]
    btc_daily = btc[23::24]
    records = run['records']
    book = B.build_book(records, s.fund, s.max_trial_drawdown, None,
                        RC.RiskCalls(world.start, s.max_floor_drawdown, s.max_gross_leverage), None,
                        dict(zip(dates, (CAPITAL * btc_daily / btc_daily[0]).tolist())))
    floors, curves = [], []
    for fl in book.floors.values():
        v, by = fl.capital, dict(fl.equity)
        curve = [v := float(by.get(d, v)) for d in dates]
        curves.append(curve)
        floors.append(dict(id=fl.id, name=B.FLOOR_NAMES[fl.id], equity=_r(curve)))
    money = _money(plan, s, list(zip(dates, np.sum(curves, axis=0).tolist())))
    end = money['closed'] if money['closed'] is not None else n
    nav = money['nav'][:end + 1] + [money['nav'][end]] * (n - end)
    trading = np.sum(curves, axis=0)
    costs = trading - np.array(money['nav'])

    strategies, deals, deal_count = [], [], 0
    by_agent = {}
    for r in records:
        worth, inside = dict(r.equity), book.exposure(r.id)
        held = []
        for d, dollars in sorted(inside.items()):
            before = worth.get(d - dt.timedelta(days=1))
            if at[d] <= end and before is not None and d in worth:
                held.append([at[d], round(dollars * before, 2), round(dollars * (worth[d] - before), 4)])
        states, prev = [], None
        first = book.floors[r.floor].dates[0]
        for t, state in enumerate(book.status_history(r.id)):
            i = at[first] + t
            if state != prev and state is not None and i <= end:
                states.append([i, state])
            prev = state
        k = len(strategies)
        strategies.append(dict(id=r.id, name=r.name, floor=r.floor, family=r.family, source=r.source, agent=r.discovered_by,
                               symbols=list(r.symbols), joined=run['joined'][r.id], states=states, held=held,
                               made=round(sum(h[2] for h in held), 2), trades=r.trades))
        if r.discovered_by:
            by_agent[r.discovered_by] = r.id
        for t in run['trades'][r.id]:
            d = dt.date.fromisoformat(t['entry_time'][:10])
            dollars = inside.get(d, 0.0)
            if not dollars or at.get(d, n + 1) > end:
                continue
            deal_count += 1
            out = t.get('exit_time')
            pnl = float(t['pnl']) - float(t.get('funding') or 0.0) if t.get('pnl') is not None else None
            deals.append([_hours(t['entry_time'], world.start), _hours(out, world.start) if out else None, k,
                          0 if r.family == 'trend' else 1 if str(t['side']).startswith('long') else -1,
                          round(dollars * float(t['notional']), 2), round(dollars * pnl, 2) if pnl is not None else None])
    deals.sort(key=lambda x: (x[0], x[2]))
    made = sum(x['made'] for x in strategies)
    agents = _agents(lab, world.start, by_agent, end) if lab else []
    hold = metrics.buy_and_hold(btc_daily[:end + 1], Costs(), sum(f.capital for f in book.floors.values()))
    charged = np.arange(end + 1) * money['monthly'] / treasury.MONTH_DAYS
    summary = dict(
        start_capital=round(float(trading[0]), 2), final=round(nav[end], 2), survived=money['closed'] is None,
        closed_on=dates[end].isoformat() if money['closed'] is not None else None, days=end,
        lowest=round(min(nav), 2), highest=round(max(nav), 2), trading=round(float(trading[end] - trading[0]), 2),
        costs=round(float(costs[end]), 2), top_up=round(money['top_up'], 2), held_bitcoin=round(float(hold[-1] - charged[-1]), 2),
        trials=run['trials'][end], graduates=run['graduates'][end], trades=deal_count,
        best_strategy=max(strategies, key=lambda x: x['made'])['name'] if strategies else None)
    replay = dict(
        start=world.start.isoformat(), days=n, closed=money['closed'], close_level=round(money['level'], 2),
        nav=_r(nav), nav_if_kept_open=_r(money['nav']), costs=_r(costs), btc=_r(btc_daily), btc_hours=_r(btc[24:]),
        hold=_r((np.array(hold) - charged)), floors=floors, strategies=strategies, other_made=round(float(trading[end] - trading[0]) - made, 2),
        traders=[dict(id=t['id'], name=t['name'], floor=fl.id, worth=_r(t['sleeve'])) for fl in book.floors.values() for t in fl.traders],
        trades=deals[:MAX_TRADES], trade_count=deal_count, agents=agents, trials=run['trials'], graduates=run['graduates'],
        rooms=[dict(id=r['id'], name=r['name'], families=list(r['families'])) for r in (lab.rooms() if lab else [])],
        drawn_from=[d.isoformat() for d in world.traded_from],
        events=_events(world, book, run, agents, strategies, money, dates, at, end, fund))
    return dict(summary=summary, replay=replay)


def _r(xs) -> list[float]:
    return [round(float(x), 2) for x in xs]


def _hours(iso: str, start: dt.date) -> float:
    return round((parse_time(iso) - day_ms(start)) / 3_600_000, 2)


def _day(stamp: str, start: dt.date) -> int:
    return (dt.date.fromisoformat(stamp[:10]) - start).days


def _agents(lab: Lab, start: dt.date, strategy_of: dict[str, str], end: int) -> list[dict]:
    """Every agent's life: born, one row per generation [day, best validation score so far], and how it ended."""
    out = []
    for a in lab.store.agents():
        born = _day(a.created_at, start)
        if born > end:
            continue
        gens = [[_day(g['created_at'], start), None if g['best_validation'] is None else round(g['best_validation'], 2)]
                for g in lab.store.curve(a.id)]
        over = a.state in ('graduated', 'retired')
        left = _day(a.last_activity, start) if over else None
        out.append(dict(id=a.id, room=a.room_id, family=a.family, born=born, generations=[g for g in gens if g[0] <= end],
                        ended=left if left is not None and left <= end else None,
                        outcome=a.state if left is not None and left <= end else None, strategy=strategy_of.get(a.id)))
    return out


def _events(world, book, run, agents, strategies, money, dates, at, end, fund) -> list[list]:
    """[day, kind, text], oldest first: what a person following the fund would want to be told."""
    out = []
    for x in strategies:
        if x['source'] == 'seed':
            out.append([0, 'joined', f'{x["name"]} is in the {B.FLOOR_NAMES[x["floor"]]} pool from the start.'])
        for i, state in x['states']:
            floor = B.FLOOR_NAMES[x['floor']]
            text = {'active': f'{x["name"]} may now be traded on the {floor} floor.',
                    'probation': f'{x["name"]} is on probation: it fell too far or trailed its coin too long. Traders drop it.',
                    'retired': f'{x["name"]} is retired after repeated probation.'}.get(state)
            if text:
                out.append([i, state, text])
    for a in agents:
        if a['outcome'] == 'graduated':
            out.append([a['ended'], 'graduated', f'Agent {a["id"]} passed the gate with a {a["family"].replace("_", " ")} strategy.'])
        elif a['outcome'] == 'retired':
            out.append([a['ended'], 'gave_up', f'Agent {a["id"]} ({a["family"].replace("_", " ")}) stopped improving and was replaced.'])
    for fl in book.floors.values():
        for tr in fl.traders:
            before = None
            for d, w, _ in tr['rebalances']:
                names = sorted(((x, fl.records[k].name) for k, x in w.items() if x >= 0.005), key=lambda p: (-p[0], p[1]))
                picks = {n for _, n in names}
                if picks != before and (picks or before):
                    what = 'holds ' + ', '.join(f'{n} {x:.0%}' for x, n in names) if names else 'moved to cash'
                    out.append([at[d], 'traded', f'{tr["name"]} {what}.'])
                before = picks
            for c in book._changes(fl, tr):
                if c['action'] != 'hold':
                    did = 'cut its positions' if c['action'] == 'cut' else 'hedged with a short in bitcoin'
                    out.append([at[c['date']], 'risk', f'{tr["name"]} {did}. {c["reason"]}'])
    for t in fund.store.tuning_log() if fund else []:
        bar = 'reach the final test' if t['name'] == 'min_validation_sharpe' else 'graduate'
        out.append([_day(t['ts'], world.start), 'gate', f'The bar to {bar} went {"up" if t["new"] > t["old"] else "down"} '
                                                        f'from {t["old"]:.1f} to {t["new"]:.1f}.'])
    if money['closed'] is not None:
        out.append([money['closed'], 'closed', f'The fund closed: it could no longer cover its costs. '
                                               f'${money["top_up"]:,.0f} more from you would have kept it open to the end.'])
    return sorted((e for e in out if e[0] <= end), key=lambda e: e[0])
