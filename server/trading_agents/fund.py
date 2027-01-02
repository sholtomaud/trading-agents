"""The fund's book: strategies ranked on forward paper results, traders, floor supervisors and the fund
(docs/rooms-plan.md, Amendment 2). Pure functions of the strategies' forward equity: no I/O here.

Every strategy is a `Record` with its forward daily equity (after full costs) and, where it has one,
its buy-and-hold benchmark on the same capital. `build_book` turns them into what the API serves:

Strategies
    `forward_stats` over its own equity. It is *warming up* until it has `min_days` forward days
    (daily returns); then it is ranked on its floor by forward Sharpe (annualised daily Sharpe, the
    vendored report's formula). Each day after that it goes on *probation* while its drawdown from
    its peak passes the floor's limit ([risk] max_trial_drawdown) or it has trailed its
    buy-and-hold for `trail_days` days running, and back to *active* when neither holds; its
    `probations_to_retire`-th probation *retires* it for good. Retired strategies stay listed,
    unranked. Backtest numbers ride along and never decide anything.

Traders
    At each day's close a trader picks weights over its floor's ranked, active strategies using
    only results up to that close; the weights earn the strategies' returns from the next day on
    (no lookahead). What is not invested is cash and earns nothing. Several traders may hold the
    same strategy. A trader's unit return is the weighted sum of its strategies' daily returns.

Floor supervisor
    Every `supervisor_every_days` days at the close it splits the floor's capital between its
    traders: equal shares until the floor has `min_days` forward days, then in proportion to each
    trader's positive Sharpe over the last 30 days, with at least `min_trader_share` each (equal
    shares when no trader has a positive Sharpe). Each trader's sleeve then grows with its unit
    return, so the floor's equity is the sum of its traders' sleeves on every day.

Fund
    The sum of its floors (a floor counts at its capital before its first forward day). Floors are
    ranked on forward Sharpe when they have `min_days` forward days, otherwise on forward return
    (those after the ones ranked on Sharpe); a floor with no forward day is not ranked.

Starting again (`start`, ceo/fresh_start.py)
    The money counts from the close of `start`: floors, traders and supervisors begin there with their full
    capital. Strategies keep their whole forward record, so a trader may use evidence from before `start`, as a
    new fund would; still never from after the close it decides at. Without `start` the fund begins with its
    strategies.

Directives (docs/ceo-plan.md; `policy`, a ceo.directives.Policy)
    Read at each close, for the directives in force at that close only, so nothing decided at an
    earlier close changes: bans drop strategies from what traders may hold; max_drawdown tightens
    the probation limit; solvency caps what a floor puts at risk to its share of NAV after fixed
    costs above its share of the reserve, in strategies with a positive 30-day return; long_hold
    cuts a holding in a loss whose chance of being above its cost by its horizon is under the
    directive's threshold. Without a policy the book is exactly as above.

Risk decisions (`risk`, a risk_calls.RiskCalls)
    From the close of `risk.since` each trader then decides to hold, hedge or cut (risk_calls.py). A cut
    scales its weights down; a hedge is a BTC short it carries to the next close. Both pay costs.
    Without `risk`, or before `since`, the book is exactly as above.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import exposure as X
from . import risk_calls as RC
from .config import FundSettings

FLOORS = ('directional', 'market_neutral')
FLOOR_NAMES = {'directional': 'Directional', 'market_neutral': 'Market-neutral'}
FLOOR_DESCRIPTIONS = {
    'directional': 'Strategies that take market risk, long or short: trend, breakout, mean reversion and the '
                   'velez_gate genome.',
    'market_neutral': 'Hedged strategies such as funding carry (long spot, short perp): little net market exposure.',
}
STYLES = ('top1', 'top3', 'inverse_vol', 'momentum', 'diversifier')
STYLE_NAMES = {'top1': 'Top 1', 'top3': 'Top 3', 'inverse_vol': 'Inverse volatility', 'momentum': 'Momentum',
               'diversifier': 'Diversifier'}
STYLE_DESCRIPTIONS = {
    'top1': 'All in the floor\'s best-ranked strategy.',
    'top3': 'Equal weights in the three best-ranked strategies.',
    'inverse_vol': 'The five best-ranked strategies, weighted by the inverse of their daily volatility over the '
                   'last 30 days.',
    'momentum': 'Equal weights in up to three ranked strategies with the best positive return over the last 14 '
                'days; cash when none rose.',
    'diversifier': 'The best-ranked strategy plus up to two others whose daily returns over the last 30 days are '
                   'correlated below 0.5 with what it already holds.',
}
LOOKBACK = 30          # days of returns for volatility, correlation and the supervisor's Sharpe
MOMENTUM_DAYS = 14
MAX_CORRELATION = 0.5
SPARK_POINTS = 60
REBALANCES_SHOWN = 30
TOP_STRATEGIES = 5
YEAR = 365
STATUS_ORDER = {'active': 0, 'probation': 0, 'warming_up': 1, 'retired': 2}


@dataclass
class Record:
    """One strategy of the pool with its forward equity (after full costs)."""
    id: str
    name: str
    floor: str
    family: str
    source: str
    discovered_by: str | None
    symbols: list[str]
    params: dict[str, Any]
    params_summary: str
    code_hash: str | None
    frozen_on: dt.date
    forward_start: dt.date
    trial_id: str | None
    backtest: dict[str, Any]
    equity: list[tuple[dt.date, float]]
    benchmark: dict | None            # {'name', 'equity': [(date, value)]}
    trades: int = 0
    created_at: Any = None
    positions: list[dict] | None = None   # what it holds at its last mark (exposure.py); None is unknown
    closes: dict[dt.date, tuple[float, float]] = field(default_factory=dict)
    # positions at each daily close, over its equity: (longs + shorts, longs - shorts); a missing day is unknown


# ------------------------------------------------------------------------------- statistics

def _ann_sharpe(r: np.ndarray) -> float:
    """Annualised Sharpe of daily simple returns (the vendored report's formula); 0 without spread."""
    if len(r) < 2:
        return 0.0
    sd = float(r.std())
    return float(r.mean() / sd * math.sqrt(YEAR)) if sd > 1e-12 else 0.0


def _max_dd(v: np.ndarray) -> float:
    return float(1 - (v / np.maximum.accumulate(v)).min()) if len(v) and v.min() > 0 else 1.0


def forward_stats(equity, benchmark: dict | None, trades: int, min_days: int) -> dict:
    """ForwardStats of daily equity points [(date, value)]."""
    v = np.array([float(p[1]) for p in equity], dtype=float)
    days = max(len(v) - 1, 0)
    if days < 1:
        return dict(days=0, return_pct=None, sharpe=None, max_drawdown=None, vs_benchmark_pct=None, trades=trades)
    ret = float(v[-1] / v[0] - 1)
    vs = None
    if benchmark and benchmark.get('equity'):
        b = float(benchmark['equity'][-1][1])
        vs = (ret - (b / v[0] - 1)) * 100
    r = v[1:] / v[:-1] - 1
    return dict(days=days, return_pct=ret * 100, sharpe=_ann_sharpe(r) if days >= min_days else None,
                max_drawdown=_max_dd(v), vs_benchmark_pct=vs, trades=trades)


def spark(equity) -> list[float]:
    """The last SPARK_POINTS equity values as a multiple of the first."""
    if not equity:
        return []
    start = float(equity[0][1])
    return [float(p[1]) / start if start else 0.0 for p in equity[-SPARK_POINTS:]]


def _date(x) -> dt.date:
    return x if isinstance(x, dt.date) else dt.date.fromisoformat(str(x))


def _pct(x: float) -> str:
    return f'{x * 100:+.1f}%'.replace('-', '\u2212')


def _num(x: float) -> str:
    return f'{x:.2f}'.replace('-', '\u2212')


# ------------------------------------------------------------------------------- one floor

@dataclass
class _Floor:
    id: str
    capital: float
    records: list[Record]
    dates: list[dt.date] = field(default_factory=list)
    status: list[list[str | None]] = field(default_factory=list)     # [strategy][t]
    sharpe: np.ndarray | None = None                                  # [strategy, t]
    days: np.ndarray | None = None
    returns: np.ndarray | None = None
    present: np.ndarray | None = None
    traders: list[dict] = field(default_factory=list)
    supervision: list[tuple[dt.date, list[float]]] = field(default_factory=list)
    equity: list[tuple[dt.date, float]] = field(default_factory=list)


def _timeline(records: list[Record]) -> list[dt.date]:
    have = [r for r in records if r.equity]
    if not have:
        return []
    a = min(_date(r.equity[0][0]) for r in have)
    b = max(_date(r.equity[-1][0]) for r in have)
    return [a + dt.timedelta(days=i) for i in range((b - a).days + 1)]


def _matrices(fl: _Floor, fs: FundSettings, max_drawdown: float, policy: Any = None) -> None:
    S, T = len(fl.records), len(fl.dates)
    index = {d: i for i, d in enumerate(fl.dates)}
    E = np.full((S, T), np.nan)
    B = np.full((S, T), np.nan)
    for s, r in enumerate(fl.records):
        for d, v in r.equity:
            E[s, index[_date(d)]] = float(v)
        for d, v in (r.benchmark or {}).get('equity') or []:
            if _date(d) in index:
                B[s, index[_date(d)]] = float(v)
    R = np.full((S, T), np.nan)
    if T > 1:
        with np.errstate(invalid='ignore', divide='ignore'):
            R[:, 1:] = E[:, 1:] / E[:, :-1] - 1
    ok = np.isfinite(R)
    Rz = np.where(ok, R, 0.0)
    n = np.cumsum(ok, axis=1)
    s1, s2 = np.cumsum(Rz, axis=1), np.cumsum(Rz * Rz, axis=1)
    with np.errstate(invalid='ignore', divide='ignore'):
        mean = s1 / n
        sd = np.sqrt(np.maximum(s2 / n - mean * mean, 0.0))
        sh = np.where((n >= 2) & (sd > 1e-12), mean / sd * math.sqrt(YEAR), 0.0)
    fl.sharpe, fl.days, fl.returns, fl.present = sh, n, R, np.isfinite(E)
    fl.status = []
    for s in range(S):
        out: list[str | None] = []
        state, probations, peak, below = None, 0, 0.0, 0
        for t in range(T):
            v = E[s, t]
            if not np.isfinite(v):
                out.append(state)
                continue
            peak = max(peak, v)
            below = below + 1 if np.isfinite(B[s, t]) and v < B[s, t] else 0
            if n[s, t] < fs.min_days:
                state = 'warming_up'
            elif state != 'retired':
                limit = (policy.drawdown_limit(fl.id, fl.records[s].id, fl.dates[t],
                                               policy.setting('max_trial_drawdown', fl.dates[t], max_drawdown)) if policy
                         else max_drawdown)
                bad = (1 - v / peak) > limit or below >= fs.trail_days
                if bad and state != 'probation':
                    probations += 1
                    state = 'retired' if probations >= fs.probations_to_retire else 'probation'
                elif not bad:
                    state = 'active'
            out.append(state)
        fl.status.append(out)


def _trailing(R: np.ndarray, s: int, t: int, n: int) -> np.ndarray:
    x = R[s, max(1, t - n + 1):t + 1]
    return x[np.isfinite(x)]


def _choose(fl: _Floor, style: str, t: int, fs: FundSettings, trader: str | None = None,
            policy: Any = None) -> tuple[dict[int, float], str]:
    """A trader's weights at the close of day t, from results up to that close only."""
    recs = fl.records
    eligible = [s for s in range(len(recs)) if fl.present[s, t] and fl.status[s][t] == 'active']
    barred: list[str] = []
    if policy:
        why = {s: policy.barred(recs[s].family, recs[s].symbols, fl.id, trader, recs[s].id, fl.dates[t])
               for s in eligible}
        barred = [f'{recs[s].name} ({w})' for s, w in why.items() if w]
        eligible = [s for s in eligible if not why[s]]
    eligible.sort(key=lambda s: (-fl.sharpe[s, t], recs[s].id))
    if barred and not eligible:
        return {}, 'Holding cash: every ranked, active strategy is barred by a directive: ' + '; '.join(barred) + '.'
    if barred:
        w, reason = _choose_from(fl, style, t, fs, eligible)
        return w, reason + ' Barred by a directive: ' + '; '.join(barred) + '.'
    return _choose_from(fl, style, t, fs, eligible)


def _choose_from(fl: _Floor, style: str, t: int, fs: FundSettings, eligible: list[int]) -> tuple[dict[int, float], str]:
    recs = fl.records
    if not eligible:
        if not any(fl.days[s, t] >= fs.min_days for s in range(len(recs))):
            return {}, f'Holding cash: no strategy on the floor has {fs.min_days} forward days yet, so none is ranked.'
        return {}, 'Holding cash: no ranked strategy is active (each is on probation or retired).'
    name = lambda s: recs[s].name  # noqa: E731
    if style == 'top1':
        s = eligible[0]
        return {s: 1.0}, f'All in {name(s)}, first on forward Sharpe ({_num(fl.sharpe[s, t])}).'
    if style == 'top3':
        pick = eligible[:3]
        return ({s: 1 / len(pick) for s in pick},
                f'Equal weights in the {len(pick)} best on forward Sharpe: {", ".join(name(s) for s in pick)}.')
    if style == 'inverse_vol':
        pick = eligible[:5]
        inv = {s: 1 / max(float(_trailing(fl.returns, s, t, LOOKBACK).std()), 1e-6) for s in pick}
        tot = sum(inv.values())
        w = {s: x / tot for s, x in inv.items()}
        return w, ('The best on forward Sharpe, weighted by inverse 30-day volatility: '
                   + ', '.join(f'{name(s)} {w[s]:.0%}' for s in pick) + '.')
    if style == 'momentum':
        mom = {s: float(np.prod(1 + _trailing(fl.returns, s, t, MOMENTUM_DAYS)) - 1) for s in eligible}
        pick = sorted((s for s in eligible if mom[s] > 0), key=lambda s: (-mom[s], recs[s].id))[:3]
        if not pick:
            return {}, f'Holding cash: no ranked strategy rose over the last {MOMENTUM_DAYS} days.'
        return ({s: 1 / len(pick) for s in pick},
                f'Equal weights in the best {MOMENTUM_DAYS}-day returns among ranked strategies: '
                + ', '.join(f'{name(s)} {_pct(mom[s])}' for s in pick) + '.')
    # diversifier
    chosen = [eligible[0]]
    for s in eligible[1:]:
        if len(chosen) == 3:
            break
        if all(abs(_corr(fl.returns, s, c, t)) < MAX_CORRELATION for c in chosen):
            chosen.append(s)
    w = {s: 1 / len(chosen) for s in chosen}
    if len(chosen) == 1:
        return w, (f'Only {name(chosen[0])}, first on forward Sharpe: every other ranked strategy is correlated '
                   f'{MAX_CORRELATION} or more with it.')
    return w, (f'{name(chosen[0])}, first on forward Sharpe, plus '
               + ' and '.join(name(s) for s in chosen[1:])
               + f': daily returns correlated below {MAX_CORRELATION} over the last {LOOKBACK} days.')


def _corr(R: np.ndarray, a: int, b: int, t: int) -> float:
    x, y = R[a, max(1, t - LOOKBACK + 1):t + 1], R[b, max(1, t - LOOKBACK + 1):t + 1]
    ok = np.isfinite(x) & np.isfinite(y)
    x, y = x[ok], y[ok]
    if len(x) < 3 or x.std() < 1e-12 or y.std() < 1e-12:
        return 0.0
    return float(np.corrcoef(x, y)[0, 1])


def _trader_ids(floor: str, n: int) -> list[tuple[str, str]]:
    out = []
    for k in range(n):
        style = STYLES[k % len(STYLES)]
        suffix = f'-{k // len(STYLES) + 1}' if k >= len(STYLES) else ''
        out.append((f'{floor}-{style}{suffix}', style))
    return out


def _market(records: list[Record]) -> dict[dt.date, float]:
    """The longest BTC buy-and-hold curve among the records: what traders measure and hedge against."""
    curves = [r.benchmark['equity'] for r in records if list(r.symbols) == [RC.SYMBOL] and (r.benchmark or {}).get('equity')]
    return {_date(d): float(v) for d, v in max(curves, key=len)} if curves else {}


def _market_returns(fl: _Floor, market: dict[dt.date, float]) -> np.ndarray:
    v = np.array([market.get(d, np.nan) for d in fl.dates], dtype=float)
    out = np.full(len(v), np.nan)
    if len(v) > 1:
        out[1:] = v[1:] / v[:-1] - 1
    return out


def _fall(v: np.ndarray, start: float) -> float:
    return max(0.0, 1 - float(v[-1]) / max(start, float(v.max())))


def _risk_call(fl: _Floor, t: int, tr: dict, weights: dict[int, float], unit: np.ndarray, total: np.ndarray,
               market: np.ndarray, risk: Any, policy: Any, prev_hedge: float) -> dict:
    """One trader's hold, hedge or cut at the close of day t, from results up to that close only."""
    d = fl.dates[t]
    drawdown = (policy.drawdown_limit(fl.id, None, d, policy.setting('max_floor_drawdown', d, risk.drawdown)) if policy
                else risk.drawdown)
    leverage = min([policy.setting('max_gross_leverage', d, risk.leverage)] + [x['params']['limit'] for x in policy.in_force('max_gross_leverage', d)
                                      if policy.applies(x, fl.id, tr['id'])]) if policy else risk.leverage
    at = [(w, fl.records[s].closes.get(d)) for s, w in weights.items()]
    known = all(c is not None for _, c in at)
    a = max(1, t - LOOKBACK + 1)
    mix = np.zeros(t + 1 - a)
    for s, w in weights.items():
        x = fl.returns[s, a:t + 1]
        mix = mix + w * np.where(np.isfinite(x), x, np.nan)
    m = market[a:t + 1]
    ok = np.isfinite(mix) & np.isfinite(m)
    beta = r2 = edge = None
    if weights and ok.sum() >= RC.MIN_DAYS and ok[-1] and m[ok].std() > 1e-12 and mix[ok].std() > 1e-12:
        x, y = mix[ok], m[ok]
        r2 = float(np.corrcoef(x, y)[0, 1]) ** 2
        beta = float(((x - x.mean()) * (y - y.mean())).mean() / y.var())
        edge = float(np.prod(1 + x) - 1 - beta * (np.prod(1 + y) - 1))
    recent = mix[-MOMENTUM_DAYS:]
    r = RC.Readings(
        invested=sum(weights.values()), own_fall=_fall(unit, 1.0), floor_fall=_fall(total, fl.capital),
        drawdown_limit=drawdown, gross=sum(w * c[0] for w, c in at) if known else None,
        net=sum(w * c[1] for w, c in at) if known else None, leverage_limit=leverage, beta=beta, r2=r2, edge=edge,
        recent=float(np.prod(1 + recent[np.isfinite(recent)]) - 1), prev_hedge=prev_hedge)
    c = RC.decide(r)
    return dict(action=c.action, kept=c.kept, hedge=c.hedge, reason=c.reason, invested=r.invested,
                fall=max(r.own_fall, r.floor_fall), drawdown_limit=drawdown, leverage=r.gross, leverage_limit=leverage)


def _run_floor(fl: _Floor, fs: FundSettings, policy: Any = None, fund_start: dt.date | None = None,
               fund_capital: float | None = None, risk: Any = None, market: dict[dt.date, float] | None = None,
               start: dt.date | None = None) -> None:
    T, N = len(fl.dates), fs.traders_per_floor
    ids = _trader_ids(fl.id, N)
    fl.traders = []
    for tid, style in ids:
        name = f'{FLOOR_NAMES[fl.id]} {STYLE_NAMES[style]}' + (tid[len(fl.id) + 1 + len(style):] if tid.count('-') > 1 else '')
        fl.traders.append(dict(id=tid, style=style, name=name, units=[], weights={}, rebalances=[], sleeve=[],
                               calls=[]))
    t0 = next((t for t, d in enumerate(fl.dates) if start is None or d >= start), None)
    if t0 is None:      # no day yet since the fund started
        return
    R = np.where(np.isfinite(fl.returns), fl.returns, 0.0)
    # Day by day: each trader's unit grows with the weights it chose at the previous close; the
    # supervisor re-splits at its closes; then each trader chooses for the next day.
    U = np.ones((N, T))
    sleeves = np.zeros((N, T))
    fl.supervision = []
    every, cap = fs.supervisor_every_days, fl.capital
    prev: list[Any] = [None] * N
    weights: list[dict[int, float]] = [{} for _ in range(N)]
    M = _market_returns(fl, market or {}) if risk else None
    kept, hedge, cost = [1.0] * N, [0.0] * N, [0.0] * N     # each trader's last risk decision and what it cost
    for t in range(t0, T):
        if t > t0:
            for i in range(N):
                r = sum(w * R[s, t] for s, w in weights[i].items())
                if hedge[i]:
                    r -= hedge[i] * ((float(M[t]) if np.isfinite(M[t]) else 0.0) + RC.FUNDING)
                U[i, t] = U[i, t - 1] * (1 + r - cost[i])
            sleeves[:, t] = sleeves[:, t - 1] * (U[:, t] / U[:, t - 1])
        if (t - t0) % every == 0:
            shares = _shares(U[:, t0:], t - t0, fs)
            total = cap if t == t0 else float(sleeves[:, t].sum())
            sleeves[:, t] = np.array(shares) * total
            fl.supervision.append((fl.dates[t], shares))
        for i, tr in enumerate(fl.traders):
            w, reason = _choose(fl, tr['style'], t, fs, tr['id'], policy)
            if policy:
                w, reason = _obey(fl, t, w, reason, float(sleeves[:, t].sum()), policy,
                                  fund_start or fl.dates[0], fund_capital or fl.capital)
            cost[i] = 0.0
            if risk and fl.dates[t] >= risk.since:
                c = _risk_call(fl, t, tr, w, U[i, :t + 1], sleeves[:, :t + 1].sum(axis=0), M, risk, policy, hedge[i])
                size = c['invested'] * max(1.0, c['leverage'] or 0.0)
                cost[i] = RC.COST * (size * abs(c['kept'] - kept[i]) + abs(c['hedge'] - hedge[i]))
                kept[i], hedge[i] = c['kept'], c['hedge']
                w = {s: x * kept[i] for s, x in w.items() if x * kept[i] > 0}
                if c['action'] != 'hold':
                    reason += f' Risk: {c["reason"]}'
                tr['calls'].append((fl.dates[t], c))
            key = tuple(sorted((s, round(x, 6)) for s, x in w.items()))
            if key != prev[i]:
                tr['rebalances'].append((fl.dates[t], dict(w), reason))
                prev[i] = key
            weights[i] = w
            tr['weights'] = w
    for i, tr in enumerate(fl.traders):
        tr['units'] = U[i].tolist()
        tr['sleeve'] = sleeves[i].tolist()
    fl.equity = [(d, float(sleeves[:, t].sum())) for t, d in enumerate(fl.dates) if t >= t0]


def _obey(fl: _Floor, t: int, weights: dict[int, float], reason: str, floor_equity: float, policy: Any,
          fund_start: dt.date, fund_capital: float) -> tuple[dict[int, float], str]:
    """The long_hold and solvency directives in force at the close of day t, applied to a trader's choice."""
    from .ceo import runway
    d, recs = fl.dates[t], fl.records
    for s in sorted(weights):
        for x in policy.long_holds(fl.id, recs[s].id, d):
            r = fl.returns[s, 1:t + 1]
            r = r[np.isfinite(r)]
            logs = np.log1p(r)
            value = float(logs.sum())
            if value >= 0 or s not in weights:
                continue
            post = runway.posterior(logs, policy.prior_days, policy.prior_vol_annual, policy.prior_edge_annual)
            left = max(1, x['params']['horizon_days'] - len(r))
            p = runway.p_gain(post, value, left)
            if p < x['params']['min_p_gain']:
                del weights[s]
                reason += (f' Long hold (directive {x["id"]}): {recs[s].name} is {_pct(math.expm1(value))} on its '
                           f'cost and has a {p:.0%} chance of being above it in {left} days, under '
                           f'{x["params"]["min_p_gain"]:.0%}: cut to cash.')
    months = policy.reserve_months(d)
    if months is not None and weights and floor_equity > 0:
        share = fl.capital / fund_capital
        nav = floor_equity - share * policy.costs_through(fund_start, d)
        reserve = share * months * policy.monthly_at(d)
        room = min(1.0, max(0.0, (nav - reserve) / floor_equity))
        if sum(weights.values()) > room + 1e-12:
            gen = {s: w for s, w in weights.items()
                   if float(np.prod(1 + _trailing(fl.returns, s, t, LOOKBACK))) - 1 > 0}
            tot = sum(gen.values())
            scale = min(1.0, room / tot) if tot > 0 else 0.0
            weights = {s: w * scale for s, w in gen.items() if w * scale > 0}
            reason += (f' Solvency (directive): this floor\'s NAV after costs, ${nav:,.0f}, must keep its '
                       f'${reserve:,.0f} share of the {months:g}-month reserve, so {sum(weights.values()):.0%} is at '
                       f'risk, only in strategies that made money over the last {LOOKBACK} days; the rest is '
                       'cash.').replace('$-', '\u2212$')
    return weights, reason


def _shares(U: np.ndarray, t: int, fs: FundSettings) -> list[float]:
    N = U.shape[0]
    if t < fs.min_days:
        return [1 / N] * N
    a = max(0, t - LOOKBACK)
    raw = [max(0.0, _ann_sharpe(U[i, a + 1:t + 1] / U[i, a:t] - 1)) for i in range(N)]
    tot = sum(raw)
    if tot <= 0:
        return [1 / N] * N
    m = fs.min_trader_share
    return [m + (1 - N * m) * x / tot for x in raw]


# ------------------------------------------------------------------------------- the book

class Book:
    """Everything the fund API serves, computed once from the pool's records."""

    def __init__(self, records: list[Record], fs: FundSettings, max_drawdown: float, policy: Any = None,
                 risk: Any = None, btc_close: tuple[dt.date, float] | None = None,
                 market: dict[dt.date, float] | None = None, start: dt.date | None = None):
        self.fs, self.max_drawdown, self.policy = fs, max_drawdown, policy
        self.risk, self.btc_close = risk, btc_close     # btc_close: BTC's price at the last close, if known
        market = (market or _market(records)) if risk else {}     # `market`: BTC's curve, where the caller has it
        self.floors: dict[str, _Floor] = {}
        for f in FLOORS:
            fl = _Floor(f, fs.capital(f), sorted((r for r in records if r.floor == f), key=lambda r: r.id))
            fl.dates = _timeline(fl.records)
            self.floors[f] = fl
        starts = [fl.dates[0] for fl in self.floors.values() if fl.dates]
        ends = [fl.dates[-1] for fl in self.floors.values() if fl.dates]
        self.first_day, self.last_day = (min(starts), max(ends)) if starts else (None, None)   # of the evidence
        self.start = max(self.first_day, start) if starts and start else self.first_day        # of the money
        capital = sum(fl.capital for fl in self.floors.values())
        for fl in self.floors.values():
            _matrices(fl, fs, max_drawdown, policy)
            _run_floor(fl, fs, policy, self.start, capital, risk, market, start)
        self._strategies: dict[str, dict] = {}
        self._traders: dict[str, dict] = {}
        for fl in self.floors.values():
            self._build_floor(fl)

    # -- strategies

    def _build_floor(self, fl: _Floor) -> None:
        held: dict[str, list[dict]] = {}
        for tr in fl.traders:
            for s, w in tr['weights'].items():
                held.setdefault(fl.records[s].id, []).append(dict(id=tr['id'], name=tr['name'], weight=w))
        rows = []
        for s, r in enumerate(fl.records):
            status = fl.status[s][-1] if fl.dates and fl.status[s] and fl.status[s][-1] else 'warming_up'
            stats = forward_stats(r.equity, r.benchmark, r.trades, self.fs.min_days)
            if stats['days'] < self.fs.min_days:
                status = 'warming_up'
            bt = {k: r.backtest.get(k) for k in ('window_start', 'window_end', 'sharpe', 'return_pct', 'trades',
                                                 'deflated_sharpe', 'n_trials')}
            hb = held.get(r.id, [])
            rows.append(dict(id=r.id, name=r.name, floor=r.floor, family=r.family, source=r.source,
                             discovered_by=r.discovered_by, symbols=list(r.symbols), params_summary=r.params_summary,
                             frozen_on=r.frozen_on, forward_start=r.forward_start, status=status, rank=None,
                             forward=stats, backtest=bt, traders=len(hb), spark=spark(r.equity), params=r.params,
                             code_hash=r.code_hash, trial_id=r.trial_id, equity=list(r.equity),
                             benchmark=r.benchmark, held_by=hb, _created=r.created_at))
        ranked = sorted((x for x in rows if x['status'] in ('active', 'probation')),
                        key=lambda x: (-(x['forward']['sharpe'] or 0.0), x['id']))
        for i, x in enumerate(ranked):
            x['rank'] = i + 1
        for x in rows:
            self._strategies[x['id']] = x
        # traders
        for i, tr in enumerate(fl.traders):
            self._traders[tr['id']] = self._trader(fl, i, tr)

    def _order(self, xs: list[dict]) -> list[dict]:
        return sorted(xs, key=lambda x: (STATUS_ORDER[x['status']], x['rank'] if x['rank'] is not None else 0,
                                         -x['forward']['days'] if x['rank'] is None else 0, x['id']))

    @staticmethod
    def _summary(x: dict) -> dict:
        return {k: v for k, v in x.items() if k not in ('params', 'code_hash', 'trial_id', 'equity', 'benchmark',
                                                         'held_by', '_created')}

    def strategy(self, sid: str) -> dict | None:
        x = self._strategies.get(sid)
        return None if x is None else {k: v for k, v in x.items() if k != '_created'}

    def strategies(self) -> list[dict]:
        return [self.strategy(k) for k in self._strategies]

    def ranked_on(self) -> str:
        return (f'Forward paper Sharpe (annualised, daily, after full costs) among strategies with at least '
                f'{self.fs.min_days} forward days; the rest are warming up. Backtest numbers never decide a rank.')

    def leaderboard(self, floor: str | None = None, status: str | None = None, ranked: bool | None = None,
                    limit: int | None = None, offset: int = 0) -> dict:
        on_floor = [x for x in self._strategies.values() if floor is None or x['floor'] == floor]
        ranked_total = sum(1 for x in on_floor if x['rank'] is not None)
        xs = [x for x in on_floor if (status is None or x['status'] == status)
              and (ranked is None or (x['rank'] is not None) == ranked)]
        if floor is None:
            xs = sorted(xs, key=lambda x: (STATUS_ORDER[x['status']], -(x['forward']['sharpe'] or 0.0)
                                           if x['rank'] is not None else 0, -x['forward']['days'], x['id']))
        else:
            xs = self._order(xs)
        page = xs[offset:offset + limit] if limit is not None else xs[offset:]
        return dict(floor=floor, ranked_on=self.ranked_on(), min_days=self.fs.min_days, total=len(xs),
                    ranked_total=ranked_total, offset=offset, limit=limit if limit is not None else len(xs),
                    strategies=[self._summary(x) for x in page])

    def status_history(self, sid: str) -> list[str | None]:
        for fl in self.floors.values():
            for s, r in enumerate(fl.records):
                if r.id == sid:
                    return list(fl.status[s])
        return []

    # -- traders

    def _trader(self, fl: _Floor, i: int, tr: dict) -> dict:
        fs = self.fs
        N = fs.traders_per_floor
        since = len(fl.dates) - len(fl.equity)      # the trader's first day: the fund's start
        units = list(zip(fl.dates, tr['units']))[since:]
        stats = forward_stats(units, None, sum(1 for _, w, _ in tr['rebalances'] if w), fs.min_days)
        if fl.supervision:
            d_last, shares = fl.supervision[-1]
            t_last = fl.dates.index(d_last)
            share = shares[i]
            capital = share * float(sum(t['sleeve'][t_last] for t in fl.traders))
            equity_now = tr['sleeve'][-1]
            # Each day's gain on what it held: the day's close before any re-split, less the previous close.
            pnl = sum(v * (u1 / u0 - 1) for v, u0, u1 in zip(tr['sleeve'], tr['units'], tr['units'][1:]))
        else:
            share, capital, equity_now, pnl = 1 / N, fl.capital / N, fl.capital / N, 0.0
        holdings = [dict(strategy_id=fl.records[s].id, strategy_name=fl.records[s].name, weight=w)
                    for s, w in sorted(tr['weights'].items(), key=lambda x: (-x[1], fl.records[x[0]].id))]
        rebal = [dict(date=d, holdings=[dict(strategy_id=fl.records[s].id, strategy_name=fl.records[s].name, weight=w)
                                        for s, w in sorted(w8.items(), key=lambda x: (-x[1], fl.records[x[0]].id))],
                      reason=why) for d, w8, why in reversed(tr['rebalances'])][:REBALANCES_SHOWN]
        return dict(id=tr['id'], name=tr['name'], floor=fl.id, style=tr['style'],
                    style_description=STYLE_DESCRIPTIONS[tr['style']], capital=capital, capital_share=share,
                    equity_now=equity_now, pnl=pnl, forward=stats, holdings=holdings, spark=spark(units),
                    equity=list(zip(fl.dates, tr['sleeve']))[since:], rebalances=rebal)

    def happenings(self) -> list[dict]:
        """What the floors decided, day by day, for the event log: strategies ranking, going on probation or
        retiring, traders rebalancing and supervisors re-splitting capital. Each has a stable key."""
        out = []
        for fl in self.floors.values():
            floor = FLOOR_NAMES.get(fl.id, fl.id)
            for s, r in enumerate(fl.records):
                hist = fl.status[s] if s < len(fl.status) else []
                prev = None
                for t, cur in enumerate(hist):
                    if cur != prev and cur in ('active', 'probation', 'retired') and t < len(fl.dates):
                        d = fl.dates[t]
                        sh = float(fl.sharpe[s, t]) if fl.sharpe is not None and np.isfinite(fl.sharpe[s, t]) else None
                        if cur == 'active':
                            again = ' again, off probation' if prev == 'probation' else ''
                            msg = (f'{r.name} ranks on the {floor} floor{again}'
                                   + (f', forward Sharpe {sh:.2f}.' if sh is not None else '.'))
                            kind = 'strategy_ranked'
                        elif cur == 'probation':
                            msg = (f'{r.name} is on probation on the {floor} floor: its forward drawdown passed the '
                                   'limit or it trailed buy-and-hold too long. Traders drop it.')
                            kind = 'strategy_probation'
                        else:
                            msg = f'{r.name} is retired after its third probation. It stays listed; no trader holds it.'
                            kind = 'strategy_retired'
                        out.append(dict(date=d, kind=kind, key=f'status:{r.id}:{d}:{cur}', message=msg))
                    prev = cur
            names = {i: tr['name'] for i, tr in enumerate(fl.traders)}
            for tr in fl.traders:
                for d, w, why in tr['rebalances']:
                    ws = sorted(w.items(), key=lambda kv: -kv[1])
                    held = ', '.join(f'{x:.0%} {fl.records[k].name}' for k, x in ws if x >= 0.005)
                    what = f'now holds {held}' if held else 'moved to cash'
                    reason = f' {why}' if why else ''
                    out.append(dict(date=d, kind='rebalanced', key=f"rebalance:{tr['id']}:{d}",
                                    message=f"{tr['name']} {what}.{reason}"))
                for c in self._changes(fl, tr):
                    if c['action'] != 'hold' or c['back']:
                        did = {'hold': 'went back to its full positions', 'cut': 'cut its positions',
                               'hedge': f'hedged with a BTC short of ${c["hedge_usd"]:,.0f}'}[c['action']]
                        out.append(dict(date=c['date'], kind='risk_call', key=f"risk:{tr['id']}:{c['date']}",
                                        message=f"{tr['name']} {did}. {c['reason']}"))
            for d, shares in fl.supervision:
                split = ', '.join(f'{names[i]} {x:.0%}' for i, x in enumerate(shares) if i in names)
                out.append(dict(date=d, kind='capital_split', key=f'split:{fl.id}:{d}',
                                message=f"The {floor} supervisor split the floor's capital: {split}."))
        return out

    def trader(self, tid: str) -> dict | None:
        return self._traders.get(tid)

    def trader_ids(self, floor: str) -> list[str]:
        return [t['id'] for t in self.floors[floor].traders]

    def trader_units(self, tid: str) -> list[float]:
        for fl in self.floors.values():
            for tr in fl.traders:
                if tr['id'] == tid:
                    return list(tr['units'])
        return []

    def exposure(self, sid: str) -> dict[dt.date, float]:
        """For each day, the fund's dollars in strategy `sid` per dollar of the strategy's own equity, as held
        through that day (chosen at the previous close). Empty when no trader held it."""
        for fl in self.floors.values():
            idx = next((i for i, r in enumerate(fl.records) if r.id == sid), None)
            if idx is None:
                continue
            value = {_date(d): float(v) for d, v in fl.records[idx].equity}
            out: dict[dt.date, float] = {}
            for tr in fl.traders:
                changes = tr['rebalances']
                k, w = 0, 0.0
                for t in range(1, len(fl.dates)):
                    while k < len(changes) and changes[k][0] <= fl.dates[t - 1]:
                        w = changes[k][1].get(idx, 0.0)
                        k += 1
                    v = value.get(fl.dates[t - 1])
                    if w and v:
                        out[fl.dates[t]] = out.get(fl.dates[t], 0.0) + tr['sleeve'][t - 1] * w / v
            return out
        return {}

    def supervisor_history(self, floor: str) -> list[tuple[dt.date, list[float]]]:
        return list(self.floors[floor].supervision)

    # -- floors and the fund

    def _floor_summary(self, fl: _Floor) -> dict:
        stats = forward_stats(fl.equity, None, 0, self.fs.min_days)
        xs = [x for x in self._strategies.values() if x['floor'] == fl.id]
        best = next((x for x in xs if x['rank'] == 1), None)
        return dict(id=fl.id, name=FLOOR_NAMES[fl.id], description=FLOOR_DESCRIPTIONS[fl.id], rank=None,
                    capital=fl.capital, equity_now=fl.equity[-1][1] if fl.equity else fl.capital, forward=stats,
                    strategies=len(xs), active_strategies=sum(1 for x in xs if x['status'] == 'active'),
                    traders=len(fl.traders), best_strategy=dict(id=best['id'], name=best['name']) if best else None,
                    spark=spark(fl.equity))

    def _ranked_floors(self) -> list[dict]:
        out = [self._floor_summary(fl) for fl in self.floors.values()]
        ranked = sorted((f for f in out if f['forward']['days'] > 0),
                        key=lambda f: (f['forward']['sharpe'] is None,
                                       -(f['forward']['sharpe'] if f['forward']['sharpe'] is not None
                                         else f['forward']['return_pct']), f['id']))
        for i, f in enumerate(ranked):
            f['rank'] = i + 1
        return out

    def floors_list(self) -> list[dict]:
        return self._ranked_floors()

    def supervisor_rule(self, fl: _Floor) -> dict:
        fs = self.fs
        rule = (f'Every {fs.supervisor_every_days} days at the close, the supervisor splits the floor\'s capital '
                f'between its {fs.traders_per_floor} traders in proportion to their positive forward Sharpe over the '
                f'last {LOOKBACK} days, with at least {fs.min_trader_share:.0%} each. Shares are equal until the '
                f'floor has {fs.min_days} forward days, or when no trader has a positive Sharpe. New shares apply '
                'from the next day.')
        last = fl.supervision[-1][0] if fl.supervision else None
        nxt = last + dt.timedelta(days=fs.supervisor_every_days) if last else None
        return dict(rule=rule, last_rebalance=last, next_rebalance=nxt)

    def floor(self, fid: str) -> dict | None:
        fl = self.floors.get(fid)
        if fl is None:
            return None
        summary = next(f for f in self._ranked_floors() if f['id'] == fid)
        xs = self._order([x for x in self._strategies.values() if x['floor'] == fid])
        traders = [{k: v for k, v in self._traders[t['id']].items() if k not in ('equity', 'rebalances')}
                   for t in fl.traders]
        return dict(summary, equity=list(fl.equity), supervisor=self.supervisor_rule(fl), traders_list=traders,
                    leaderboard=[self._summary(x) for x in xs])

    @staticmethod
    def _call(fl: _Floor, tr: dict, d: dt.date, c: dict) -> dict:
        return dict(c, date=d, trader_id=tr['id'], trader_name=tr['name'],
                    hedge_usd=c['hedge'] * tr['sleeve'][fl.dates.index(d)])

    def _changes(self, fl: _Floor, tr: dict) -> list[dict]:
        """The closes at which a trader's decision differs from the one before, oldest first; `back` marks a
        return to full positions."""
        out, prev = [], None
        for d, c in tr['calls']:
            now = (c['action'], round(c['kept'], 2), round(c['hedge'], 2))
            if now != prev:
                out.append(dict(self._call(fl, tr, d, c), back=prev is not None and c['action'] == 'hold'))
            prev = now
        return out

    def risk_calls(self, fid: str) -> dict | None:
        """What each trader of a floor last decided about its risk and why, and the changes before it."""
        fl = self.floors.get(fid)
        if fl is None:
            return None
        now = [self._call(fl, tr, *tr['calls'][-1]) for tr in fl.traders if tr['calls']]
        past = [c for tr in fl.traders for c in self._changes(fl, tr)]
        past.sort(key=lambda c: (-c['date'].toordinal(), c['trader_id']))
        name = FLOOR_NAMES[fid]
        first = self.risk.since if self.risk else None
        if not self.risk:
            summary = f'The {name} traders are not making risk decisions.'
        elif not now:
            summary = (f'The {name} traders make their first risk decisions at the close of {first} (00:00 UTC the next '
                       'day). Results before that are not changed.')
        else:
            count = {a: sum(1 for c in now if c['action'] == a and c['invested'] > 0) for a in ('hold', 'hedge', 'cut')}
            idle = sum(1 for c in now if c['invested'] <= 0)
            parts = [f'{n} {verb}' for n, verb in ((count['cut'], 'cut positions'), (count['hedge'], 'hedged'),
                                                 (count['hold'], 'kept full positions'), (idle, 'held only cash')) if n]
            summary = f'At the close of {now[0]["date"]}, of {len(now)} traders: ' + ', '.join(parts) + '.'
        rules = RC.rules(self.risk.drawdown, self.risk.leverage) if self.risk else []
        return dict(floor=fid, deciding=bool(self.risk), since=first, summary=summary, traders=now,
                    history=past[:REBALANCES_SHOWN], rules=rules)

    def hedge_usd(self, fid: str) -> float:
        """The BTC the floor's traders are short as a hedge after the latest close."""
        return sum(tr['calls'][-1][1]['hedge'] * tr['sleeve'][-1] for tr in self.floors[fid].traders if tr['calls'])

    def floor_risk(self, fid: str, limits: dict, holding: Any = None) -> dict | None:
        """What the floor holds, what that risks and what is hedged (exposure.py). `holding` is the live desk's
        (live/desk.py): a strategy that decided at or after its last mark is shown with what it holds now. It is
        read here, not kept in the book, so the book need not be rebuilt at every decision."""
        fl = self.floors.get(fid)
        if fl is None:
            return None
        held, decided = [], None
        for s, r in enumerate(fl.records):
            inside = [tr['sleeve'][-1] * tr['weights'][s] for tr in fl.traders if tr['sleeve'] and tr['weights'].get(s)]
            if inside:
                equity, positions = float(r.equity[-1][1]), r.positions
                now_ = holding(r.id) if holding is not None else None
                marked = dt.datetime.combine(_date(r.equity[-1][0]) + dt.timedelta(days=1), dt.time(), dt.timezone.utc)
                if now_ is not None and now_[0] >= marked and now_[1] > 0:
                    positions = X.desk_positions(now_[2], equity / now_[1])
                    decided = now_[0] if decided is None else max(decided, now_[0])
                held.append(X.Held(id=r.id, name=r.name, dollars=sum(inside), equity=equity,
                                   positions=positions, traders=len(inside)))
        now = fl.equity[-1][1] if fl.equity else fl.capital
        out = X.floor_risk(FLOOR_NAMES[fid], now, max([fl.capital] + [v for _, v in fl.equity]), held,
                           dict(limits, min_days=self.fs.min_days),
                           fl.dates[-1] if fl.dates else None,
                           hedges=any(r.family in X.HEDGED_FAMILIES or r.params.get('hedged') is True for r in fl.records),
                           short=self._hedge(fl), deciding=self.risk is not None)
        return dict(out, decided_at=decided)

    def _hedge(self, fl: _Floor) -> dict | None:
        value = self.hedge_usd(fl.id)
        if value <= 0:
            return None
        price = self.btc_close[1] if self.btc_close and self.btc_close[0] == fl.dates[-1] else None
        opened = []
        for tr in fl.traders:
            if tr['calls'] and tr['calls'][-1][1]['hedge']:
                k = len(tr['calls']) - 1
                while k and tr['calls'][k - 1][1]['hedge']:
                    k -= 1
                opened.append(tr['calls'][k][0])
        at = dt.datetime.combine(min(opened) + dt.timedelta(days=1), dt.time()).isoformat() + 'Z'
        return dict(symbol=RC.SYMBOL, value=value, traders=len(opened), entry_time=at, mark_price=price)

    def fund_equity(self) -> list[tuple[dt.date, float]]:
        dates = sorted({d for fl in self.floors.values() for d, _ in fl.equity})
        out = []
        for d in dates:
            total = 0.0
            for fl in self.floors.values():
                v = fl.capital
                for dd, x in fl.equity:
                    if dd > d:
                        break
                    v = x
                total += v
            out.append((d, total))
        return out

    def top_strategies(self) -> list[dict]:
        xs = list(self._strategies.values())
        ranked = sorted((x for x in xs if x['rank'] is not None), key=lambda x: (-(x['forward']['sharpe'] or 0.0), x['id']))
        warm = sorted((x for x in xs if x['status'] == 'warming_up'), key=lambda x: (-x['forward']['days'], x['id']))
        return [self._summary(x) for x in (ranked + warm)[:TOP_STRATEGIES]]

    def fund(self) -> dict:
        eq = self.fund_equity()
        capital = sum(fl.capital for fl in self.floors.values())
        curves = [dict(floor=fl.id, name=FLOOR_NAMES[fl.id],
                       equity=[(d, v / fl.equity[0][1]) for d, v in fl.equity]) for fl in self.floors.values() if fl.equity]
        return dict(as_of=eq[-1][0] if eq else None, capital=capital, equity_now=eq[-1][1] if eq else capital,
                    forward=forward_stats(eq, None, 0, self.fs.min_days), floors=self._ranked_floors(),
                    curves=curves, top_strategies=self.top_strategies())

    def created(self, sid: str) -> Any:
        x = self._strategies.get(sid)
        return x['_created'] if x else None


def build_book(records: list[Record], fs: FundSettings, max_drawdown: float, policy: Any = None, risk: Any = None,
               btc_close: tuple[dt.date, float] | None = None, market: dict[dt.date, float] | None = None,
               start: dt.date | None = None) -> Book:
    return Book(records, fs, max_drawdown, policy, risk, btc_close, market, start)
