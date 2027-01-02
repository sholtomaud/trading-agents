"""Forward replay of a frozen strategy (docs/rooms-plan.md, Amendment 2, rule 1): a job function.

`replay` runs a strategy's frozen family and parameters on archive data from its data cut-off to
the latest complete day, with full costs, through the same Method API the lab's windows use, and
returns its daily equity and buy-and-hold benchmark. It is a pure function of the archive: the same
data gives the same curve, and a longer archive only adds days at the end. Evaluations see the
history before the cut-off for their indicators to warm up, but trade only from the cut-off.

Before the first complete forward day there is nothing to show: `{'warming': reason, 'equity': []}`.
`positions` is what the strategy still holds at its last mark, for the live estimate (livefeed.py):
`open_positions` below. It is null when the coin has no spot price to follow.

Data the archive does not have is reported as `missing`; a failed evaluation as `error`.
"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from . import methods
from .methods import explorer
from .methods.base import CAPITAL, Evaluation, MarketData, Needs, iso_day, parse_time
from .types import Bars, Costs, Window
from .work import load, span

log = logging.getLogger(__name__)


def _with_capital(points: list, capital: float) -> list:
    """velez_gate's run starts at the first day's close: put the capital in front, the day before."""
    if not points:
        return points
    first = dt.date.fromisoformat(points[0][0])
    return [[(first - dt.timedelta(days=1)).isoformat(), capital]] + [list(p) for p in points]


def _entry_price(bars: Bars, trade: dict) -> float:
    """velez_gate fills at the close of its entry bar but reports the price rounded to cents, which is far
    off for a coin worth cents: read the close back."""
    i = int(bars.data[:, 0].searchsorted(parse_time(trade['entry_time']), side='right')) - 1
    return float(bars.data[max(i, 0), 4])


def _leg(symbol: str, market: str, side: str, value: float, trade: dict, entry: float, mark: float,
         spot: float) -> dict:
    return dict(symbol=symbol, market=market, side=side, value=value, entry_time=trade['entry_time'],
                entry_price=entry, mark_price=mark, units=value / spot, ref_price=spot)


def open_positions(family: str, ev: Evaluation, md: MarketData, spot: Bars | None) -> list[dict] | None:
    """What `ev` holds at its last mark, one dict per leg. [] is flat; None is unknown.

    symbol, market ('spot' | 'perp'), side ('long' | 'short'), entry_time
    value                    USD at the mark, on the strategy's own equity
    entry_price, mark_price  on the leg's own market
    units, ref_price         the same value as spot coins at that day's spot close. The live feed is spot,
                             so a perp leg follows the spot price from there; its premium is not followed.
    """
    if family == 'carry':
        out = []
        for coin, t in zip(ev.params['coins'], ev.trades, strict=True):    # one entry per coin, in order
            if t.get('exit_time') is not None:
                continue
            sym = f'{coin}USDT'
            at = {m: md.bars(sym, '1d', m).data[-1, 4] for m in ('spot', 'perp')}
            value = t['notional'] / t['entry_price'] * float(at['spot'])
            out += [_leg(sym, m, side, value, t, t['entry_price'], float(at[m]), float(at['spot']))
                    for m, side in (('spot', 'long'), ('perp', 'short'))]
        return out
    sym = ev.params['symbol']
    held = next((t for t in reversed(ev.trades) if t.get('exit_time') is None), None)
    if family == 'trend':       # each rebalance is a trade; the last one says what share is in the market
        share = float(ev.trades[-1].get('exposure_after') or 0.0) if ev.trades else 0.0
        held = ev.trades[-1] if share > 0 else None
    if held is None:
        return []
    market, bars = next((m, b) for (s, _, m), b in md._bars.items() if s == sym)
    mark = float(bars.data[-1, 4])
    entry = _entry_price(bars, held) if family == 'velez_gate' else float(held['entry_price'])
    value = share * float(ev.equity[-1][1]) if family == 'trend' else held['notional'] / entry * mark
    if spot is None or not len(spot.data) or iso_day(spot.data[-1, 0]) != str(ev.equity[-1][0]):
        return None
    return [_leg(sym, market, held['side'], value, held, entry, mark, float(spot.data[-1, 4]))]


def explorer_positions(ev: Evaluation, md: MarketData, spot_of) -> list[dict] | None:
    """`open_positions` of an explorer, which may hold several coins at once. `spot_of(symbol)` is its daily spot bars."""
    out, interval = [], ev.params['interval']
    for t in ev.trades:
        if t.get('exit_time') is not None:
            continue
        sym, spot = t['symbol'], spot_of(t['symbol'])
        if spot is None or not len(spot.data) or iso_day(spot.data[-1, 0]) != str(ev.equity[-1][0]):
            return None
        ref = float(spot.data[-1, 4])
        for market, side in explorer.legs(t):
            mark = float(md.bars(sym, interval, market).data[-1, 4])
            value = t['notional'] / t['entry_price'] * (ref if len(explorer.legs(t)) > 1 else mark)
            out.append(_leg(sym, market, side, value, t, t['entry_price'], mark, ref))
    return out


def _spot(symbol: str | None, data: dict[str, Any]) -> Bars | None:
    if symbol is None:
        return None
    md, missing = load(Needs(bars=((symbol, '1d', 'spot'),)), data)
    return None if missing else md.bars(symbol, '1d', 'spot')


def replay(family: str, universe: list[str], params: dict, start: str, end: str, data: dict[str, Any],
           costs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Daily equity of `params` traded over [start, end) (ISO dates, end exclusive) with full costs."""
    method = methods.get(family, tuple(universe))
    c = Costs(**(costs or {}))
    if c.scale < 1.0:
        raise ValueError('costs.scale below 1 would understate costs')
    try:
        method.check(params)
        window = Window('forward', dt.date.fromisoformat(start), dt.date.fromisoformat(end))
        md, missing = load(method.needs(params), span(method, dict(data, end=end), [window]))
    except (ValueError, KeyError, TypeError) as e:
        return {'error': f'{type(e).__name__}: {e}'}
    if missing:
        return {'missing': missing}
    a, b = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    if (b - a).days < 2:
        return {'warming': 'no complete forward day yet', 'equity': []}
    try:
        ev = method.evaluate(params, md, Window('forward', a, b), c)
    except ValueError as e:
        text = str(e)
        if 'fewer than two days' in text or 'no whole day' in text:
            return {'warming': text, 'equity': []}
        return {'error': f'ValueError: {text}'}
    except Exception as e:  # noqa: BLE001 - reported, never made up
        return {'error': f'{type(e).__name__}: {e}'}
    try:
        if family == 'explorer':
            positions = explorer_positions(ev, md, lambda s: _spot(s, dict(data, end=end)))
        else:
            positions = open_positions(family, ev, md, _spot(params.get('symbol'), dict(data, end=end)))
    except Exception as e:  # noqa: BLE001 - the curve stands without them: unknown, never made up
        log.warning('forward replay: %s: open positions unknown: %s: %s', family, type(e).__name__, e)
        positions = None
    equity = [list(p) for p in ev.equity]
    bench = dict(ev.benchmark) if ev.benchmark else None
    if family == 'velez_gate':
        equity = _with_capital(equity, CAPITAL)
        if bench:
            bench['equity'] = _with_capital(bench['equity'], CAPITAL)
    return {'equity': equity, 'benchmark': bench, 'trades': len(ev.trades), 'code_hash': method.code_hash(),
            'positions': positions}
