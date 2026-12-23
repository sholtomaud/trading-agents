"""Job functions the rooms submit to the pool (`trading_agents.lab.work:evaluate`).

A job evaluates a few of one agent's candidates on fixed windows of real market data from the
`SymbolCache` (the Binance public archive, or fixtures/market in tests), with full costs, and
returns what the room needs: per candidate and window the metrics (with buy-and-hold on the same
window and costs) and the behaviour descriptor, plus the daily equity when asked (the test window,
for the deflated Sharpe ratio). Nothing is written here: the room manager stores every trial.

A candidate whose data is not in the archive is reported as `missing` (nothing is evaluated and
nothing is made up); one whose evaluation raises is reported as `error`. Bars and funding are kept
in a small per-process cache, so a worker process reads each month from disk once.
"""
from __future__ import annotations

import datetime as dt
import functools
from typing import Any

from . import methods
from .data import FixtureArchive, SymbolCache
from .methods.base import CAPITAL, MarketData
from .types import Costs, Window

FUNDING_LEAD_DAYS = 31     # funding prints from a month before the history start (carry sums them per day)


WORLDS: dict[str, Any] = {}     # market 'sim': the synthetic market registered under `root` (sims/engine.py)


@functools.lru_cache(maxsize=4)
def _cache(root: str, market: str, max_bytes: int) -> SymbolCache:
    if market == 'sim':
        return WORLDS[root]
    archive = FixtureArchive() if market == 'fixtures' else None
    return SymbolCache(root, archive, max_bytes=max_bytes)


@functools.lru_cache(maxsize=64)
def _bars(root, market, max_bytes, symbol, interval, mkt, start, end):
    return _cache(root, market, max_bytes).bars(symbol, interval, mkt, start, end)


@functools.lru_cache(maxsize=4)     # a year of 1m bars is 29 MB
def _minute_bars(root, market, max_bytes, symbol, interval, mkt, start, end):
    return _cache(root, market, max_bytes).bars(symbol, interval, mkt, start, end)


@functools.lru_cache(maxsize=64)
def _funding(root, market, max_bytes, symbol, start, end):
    return _cache(root, market, max_bytes).funding(symbol, start, end)


def clear_cache() -> None:
    """Forget cached bars and close the caches (tests)."""
    _bars.cache_clear()
    _minute_bars.cache_clear()
    _funding.cache_clear()
    _cache.cache_clear()


def span(method: methods.Method, data: dict[str, Any], windows: list[Window]) -> dict[str, Any]:
    """`data` cut to what `windows` need, for a method that says how much history it reads (`lead_days`, the
    minute-bar families): the lab's whole history in 1m bars is 140 MB per symbol. Others read all of it."""
    lead = getattr(method, 'lead_days', None)
    if lead is None:
        return data
    start = min(w.start for w in windows) - dt.timedelta(days=lead)
    end = max(w.end for w in windows)
    return dict(data, history_start=max(data['history_start'], start.isoformat()), end=min(data['end'], end.isoformat()))


def load(needs: methods.Needs, data: dict[str, Any]) -> tuple[MarketData, list[str]]:
    """The bars and funding `needs` names, and what the archive does not have."""
    root, market = data['root'], data.get('market', 'archive')
    max_bytes = int(data.get('max_bytes') or 20 * 10 ** 9)
    start = dt.date.fromisoformat(data['history_start'])
    end = dt.date.fromisoformat(data['end'])
    bars, funding, missing = [], [], []
    for symbol, interval, mkt in needs.bars:
        b = (_minute_bars if interval in methods.MINUTE_INTERVALS else _bars)(root, market, max_bytes, symbol, interval, mkt, start, end)
        if len(b.data):
            bars.append(b)
        else:
            missing.append(f'{mkt} {interval} bars for {symbol}')
    for symbol in needs.funding:
        f = _funding(root, market, max_bytes, symbol, start - dt.timedelta(days=FUNDING_LEAD_DAYS), end)
        if len(f.data):
            funding.append(f)
        else:
            missing.append(f'funding for {symbol}')
    return MarketData(bars, funding), missing


def equity_values(family: str, ev) -> list[float]:
    """Daily equity from the starting capital, as the metrics see it (velez_gate's run starts at the
    first day's close, so the capital goes in front, as its evaluate does for the metrics)."""
    v = [float(p[1]) for p in ev.equity]
    return [CAPITAL] + v if family == 'velez_gate' else v


def evaluate(family: str, universe: list[str], candidates: list[dict], windows: list[list[str]],
             data: dict[str, Any], costs: dict[str, Any] | None = None, equity: bool = False) -> dict[str, Any]:
    """Evaluate each candidate on each window. `windows` are [kind, start, end] (ISO dates, end exclusive)."""
    method = methods.get(family, tuple(universe))
    c = Costs(**(costs or {}))
    if c.scale < 1.0:
        raise ValueError('costs.scale below 1 would understate costs')
    wins = [Window(k, dt.date.fromisoformat(a), dt.date.fromisoformat(b)) for k, a, b in windows]
    results = []
    for params in candidates:
        try:
            method.check(params)
            md, missing = load(method.needs(params), span(method, data, wins))
        except (ValueError, KeyError, TypeError) as e:
            results.append({'error': f'{type(e).__name__}: {e}'})
            continue
        if missing:
            results.append({'missing': missing})
            continue
        evals = {}
        try:
            for w in wins:
                ev = method.evaluate(params, md, w, c)
                out = {'metrics': ev.metrics, 'behaviour': list(method.behaviour(ev))}
                if equity:
                    out['equity'] = equity_values(family, ev)
                evals[w.kind] = out
        except Exception as e:  # noqa: BLE001 - one candidate's failure is reported, the rest still run
            results.append({'error': f'{type(e).__name__}: {e}'})
            continue
        results.append({'evals': evals})
    return {'code_hash': method.code_hash(), 'results': results}


def generation(family: str, universe: list[str], candidates: list[dict], train: list[str], validation: list[str],
               data: dict[str, Any], filled: list[str], bins: int, novelty_weight: float,
               costs: dict[str, Any] | None = None, complexity_cost: float = 0.0,
               folds: list[list[str]] | None = None, validation_equity: bool = False) -> dict[str, Any]:
    """One generation of an agent's search: every candidate on the train window, then only the one
    with the best selection fitness (train Sharpe plus the novelty bonus against the room's archive
    cells in `filled`, less `complexity_cost` per unit of the method's `size`) on the validation
    window, and on each of the validation `folds` when given. Fitness never sees validation data.
    With `validation_equity` the validation window's daily equity comes back too (for its deflated
    Sharpe ratio); the folds' does not."""
    from .archive import cell, novelty, score
    out = evaluate(family, universe, candidates, [train], data, costs)
    taken = frozenset(filled)
    best, best_score = None, None
    for i, r in enumerate(out['results']):
        if 'evals' not in r:
            continue
        ev = r['evals']['train']
        r['novel'] = novelty(ev['behaviour'], taken, bins)
        r['cell'] = cell(ev['behaviour'], bins)
        s = score(ev['metrics'].get('sharpe'), r['novel'], novelty_weight)
        if complexity_cost and s != float('-inf'):
            s -= complexity_cost * methods.get(family, tuple(universe)).size(candidates[i])
        r['score'] = s if s != float('-inf') else None
        if best is None or (s > best_score):
            best, best_score = i, s
    out['selected'] = best
    out['validation'] = None
    if best is not None:
        v = evaluate(family, universe, [candidates[best]], [validation] + list(folds or []), data, costs,
                     equity=validation_equity)['results'][0]
        for kind, ev in v.get('evals', {}).items():
            if kind != 'validation':
                ev.pop('equity', None)
        out['validation'] = v
    return out
