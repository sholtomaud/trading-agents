"""What a floor holds, what that puts at risk, and what is hedged (issue #26). Pure functions, no I/O.

A floor's traders hold strategies, and strategies hold positions. A floor's position is therefore the
strategy's own position scaled by the floor's dollars in that strategy over the strategy's equity.
Positions are what each strategy held at its last daily mark, one dict per leg:

    symbol, market ('spot' | 'perp'), side ('long' | 'short'), entry_time
    value                     USD at the mark, on the strategy's own equity
    entry_price, mark_price   null where the run does not say

`lab/forward.py` `open_positions` gives them for lab strategies and `seed_positions` below for the
paper trials; with the live desk on, `desk_positions` gives what it holds now. [] is flat; None is unknown, and unknown is always reported, never shown as flat.

A hedge is one strategy holding both sides of one coin (carry: long spot, short perp), because it was
built to. Two strategies that happen to be on opposite sides of a coin also cancel out, but either can
close tomorrow, so that is reported apart, as an offset. A long in one coin never hedges a short in
another. Scenarios are arithmetic on the positions held ("if every coin fell 10%"), not forecasts.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

SHOCK = 0.10        # the price move the scenarios ask about
GAP = 0.01          # how far a coin's spot and perpetual prices drift apart in the "gap" scenario
FULL = 0.95         # hedged at least this much of its exposure: "hedged"
NONE = 0.05         # hedged less than this: "unhedged"
CENT = 0.005
HEDGED_FAMILIES = ('carry',)    # families that hold both sides of a coin by design


@dataclass
class Held:
    """One strategy as a floor holds it."""
    id: str
    name: str
    dollars: float                    # the floor's money in it
    equity: float                     # the strategy's own equity at the mark
    positions: list[dict] | None      # on its own equity; None is unknown
    traders: int = 0


def seed_positions(trial: Any, trades: list) -> list[dict] | None:
    """A paper trial's open legs at its last daily mark, from its run document."""
    from .floor import _positions
    legs, base, _, _ = _positions(trial, trades)
    out = []
    for p in legs:
        value, mark, entry = p.units * p.ref_price, None, p.entry_price
        market = 'spot'
        if trial.engine == 'velez_gate':
            if len(legs) != 1:
                return None       # the marks give one total gain; it cannot be split between positions
            # One position at a time: whatever the mark is above the engine's cash is its open gain.
            gain = float(trial.equity[-1][1]) - base
            value += gain if p.side == 'long' else -gain
            market, mark = 'perp', value / p.units
        elif trial.engine == 'trend':
            mark = p.ref_price
        elif p.side == 'short':
            market, entry = 'perp', None
        out.append(dict(symbol=p.symbol, market=market, side=p.side, value=value, entry_time=p.entry_time,
                        entry_price=entry, mark_price=mark))
    return out


def desk_positions(legs: list[dict], scale: float) -> list[dict]:
    """The live desk's legs in this module's form. `scale` is the strategy's marked equity over its equity on the
    desk, so a leg stays the same share of the strategy when it is divided by the marked equity."""
    return [dict(symbol=p['symbol'], market=p['market'], side=p['side'], value=p['notional'] * scale,
                 entry_time=p['entry_time'], entry_price=p['entry_price'], mark_price=p['mark_price']) for p in legs]


def _usd(x: float) -> str:
    return f'${abs(x):,.0f}'


def _coin(symbol: str) -> str:
    return symbol[:-4] if symbol.endswith('USDT') else symbol


def _and(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else ', '.join(xs[:-1]) + ' and ' + xs[-1]


def _lines(held: list[Held], equity: float) -> list[dict]:
    out = []
    for h in held:
        scale = h.dollars / h.equity if h.equity > 0 else 0.0
        sides: dict[str, set] = {}
        for p in h.positions or []:
            sides.setdefault(p['symbol'], set()).add(p['side'])
        for p in h.positions or []:
            value = p['value'] * scale
            out.append(dict(strategy_id=h.id, strategy_name=h.name, traders=h.traders, symbol=p['symbol'],
                            market=p['market'], side=p['side'], value=value,
                            share=value / equity if equity > 0 else 0.0, entry_time=p['entry_time'],
                            entry_price=p.get('entry_price'), mark_price=p.get('mark_price'),
                            hedged=len(sides[p['symbol']]) == 2))
    return sorted(out, key=lambda p: (-p['value'], p['strategy_id'], p['symbol'], p['side']))


def _coins(lines: list[dict]) -> list[dict]:
    by: dict[str, dict[str, dict[str, float]]] = {}
    for p in lines:
        s = by.setdefault(p['symbol'], {}).setdefault(p['strategy_id'], dict(long=0.0, short=0.0))
        s[p['side']] += p['value']
    out = []
    for symbol, strategies in by.items():
        long, short = (sum(s[k] for s in strategies.values()) for k in ('long', 'short'))
        hedged = sum(min(s['long'], s['short']) for s in strategies.values())
        out.append(dict(symbol=symbol, long=long, short=short, net=long - short, hedged=hedged,
                        offset=max(0.0, min(long, short) - hedged)))
    return sorted(out, key=lambda c: (-(c['long'] + c['short']), c['symbol']))


def _scenarios(net: float, hedged: float, equity: float) -> list[dict]:
    share = lambda x: x / equity if equity > 0 else 0.0  # noqa: E731
    out = [dict(key='fall', label=f'Every coin falls {SHOCK:.0%}', pnl=-SHOCK * net),
           dict(key='rise', label=f'Every coin rises {SHOCK:.0%}', pnl=SHOCK * net)]
    if hedged > CENT:
        out.append(dict(key='gap', label=f'Futures rise {GAP:.0%} more than the coins they hedge', pnl=-GAP * hedged))
    return [dict(s, pnl=s['pnl'] + 0.0, share=share(s['pnl']) + 0.0) for s in out]


HEDGE_NAME = 'BTC hedge'     # the traders' own short (risk_calls.py); no strategy holds it


def _add_hedge(lines: list[dict], short: dict, equity: float) -> list[dict]:
    out = lines + [dict(strategy_id='', strategy_name=HEDGE_NAME, traders=short['traders'], symbol=short['symbol'],
                        market='perp', side='short', value=short['value'],
                        share=short['value'] / equity if equity > 0 else 0.0, entry_time=short['entry_time'],
                        entry_price=None, mark_price=short['mark_price'], hedged=True)]
    return sorted(out, key=lambda p: (-p['value'], p['strategy_id'], p['symbol'], p['side']))


def _summary(name: str, equity: float, r: dict) -> str:
    left_out = (f' This leaves out {_usd(r["unknown"])} in strategies whose positions are not known yet.'
                if r['unknown'] > CENT else '')
    if r['stance'] == 'unknown':
        return (f'What {name} holds is not known yet: {_usd(r["unknown"])} is in strategies that have not reported '
                'their positions.')
    if r['stance'] == 'flat':
        why = (f'{_usd(r["waiting"])} is with strategies waiting for a signal and {_usd(r["cash"])} is with no '
               'strategy') if r['waiting'] > CENT else f'all {_usd(equity)} is in cash'
        return f'{name} holds no positions: {why}. Price moves cannot change its value today.' + left_out
    gross, net = r['gross'], r['net']
    worst = min(r['scenarios'][:2], key=lambda s: s['pnl'])
    move = 'fell' if worst['key'] == 'fall' else 'rose'
    if r['stance'] == 'hedged':
        coins = _and([_coin(c['symbol']) for c in r['coins']])
        return (f'{name} holds {_usd(sum(c["long"] for c in r["coins"]))} of {coins} and is short '
                f'{_usd(sum(c["short"] for c in r["coins"]))} of the same against it, so its price risk is hedged. If '
                f'every coin {move} {SHOCK:.0%}, the floor would gain or lose about {_usd(worst["pnl"])}.') + left_out
    head = f'{name} has {_usd(gross)} in positions against {_usd(equity)} of capital'
    part = ('and none of it is hedged' if r['stance'] == 'unhedged' else f'and {r["hedged_share"]:.0%} of it is hedged')
    if abs(net) * SHOCK < 0.5:
        tail = ('Its longs and shorts are the same size, so it depends on which coins move, not on the whole market.')
    else:
        tail = f'If every coin {move} {SHOCK:.0%}, the floor would lose about {_usd(worst["pnl"])}.'
    return f'{head}, {part}. {tail}' + left_out


def _hedging(r: dict, hedges: bool, short: dict | None = None, deciding: bool = False) -> str:
    offset = max(0.0, sum(c['offset'] for c in r['coins']) - (short['value'] if short else 0.0))
    extra = (f' Positions of different strategies also cancel out {_usd(offset)} in the same coin. That is not a '
             'hedge: either strategy can close its side at any time.') if offset > CENT else ''
    if r['stance'] == 'unknown':
        return 'Not known until its strategies report their positions.'
    if r['stance'] == 'flat':
        return 'There is nothing to hedge now. ' + (
            'When its funding carry strategies take a position, they hold both sides of each coin.' if hedges else
            'None of its strategies hedges, so a position they take will carry the full price risk' + (
                ' until the traders holding it decide to hedge or cut.' if deciding else '.'))
    if short:
        how = (f'{short["traders"]} of its traders {"is" if short["traders"] == 1 else "are"} short {_usd(short["value"])} of '
               'BTC futures as a hedge. When the whole market falls, the short gains part of what the positions lose. It '
               'does not cover a fall in one coin alone.')
        if r['net'] < -CENT:
            how += (' The positions it covers have shrunk since, so the short is now larger than they are. The traders '
                    'resize it at the next close.')
        if any(c['hedged'] > CENT for c in r['coins']):
            how = 'Its funding carry strategies hold both sides of each of their coins. On top of that, ' + how
        return how + extra
    if r['stance'] == 'unhedged' and deciding:
        return ('Nothing is hedged now. Its traders decide at each close whether to hedge, cut or hold; their latest '
                'decisions are below.' + extra)
    if r['stance'] == 'unhedged':
        return ('This floor does not hedge. It takes price risk on purpose, and nothing here buys protection against a '
                'move the wrong way.' + extra)
    how = ('Each hedged coin is held twice: bought outright, and sold short in the same dollar size as a perpetual '
           'future. When the price falls, the short gains what the coin loses, and the other way round.')
    if r['stance'] == 'partly_hedged':
        how += ' The rest of the floor\'s positions are not hedged.'
    return how + extra


def _remaining(r: dict) -> list[str]:
    if not any(c['hedged'] > CENT for c in r['coins']):
        return []
    return ['Funding: the short future earns or pays a fee every few hours. When the rate is negative, the floor pays.',
            'Price gap: a coin and its future can drift apart, and the hedge covers only the move they share.',
            'Forced closing: an exchange can close a short that runs out of margin. Paper trading does not model this.']


def _limits(r: dict, equity: float, peak: float, limits: dict, enforced: bool = False) -> list[dict]:
    return [dict(key='drawdown', label='Fall from the floor\'s peak', enforced=enforced,
                 value=max(0.0, 1 - equity / peak) if peak > 0 else 0.0, limit=limits['floor_drawdown']),
            dict(key='leverage', label='Positions against capital', enforced=enforced, value=r['leverage'],
                 limit=limits['leverage'])]


def floor_risk(name: str, equity: float, peak: float, held: list[Held], limits: dict,
               as_of: dt.date | None, hedges: bool = False, short: dict | None = None, deciding: bool = False) -> dict:
    """The FloorRisk of one floor. `limits`: leverage, floor_drawdown and strategy_drawdown (and min_days).
    `hedges`: whether any strategy in its pool is built to hold both sides of a coin. `short`: the BTC short its
    traders hold as a hedge. `deciding`: whether they act on the limits themselves (risk_calls.py)."""
    held = [h for h in held if h.dollars > CENT]
    lines = _lines(held, equity)
    coins = _coins(lines)
    money = lambda test: sum(h.dollars for h in held if test(h.positions))  # noqa: E731
    gross = sum(p['value'] for p in lines)
    net = sum(c['net'] for c in coins)
    hedged = sum(c['hedged'] for c in coins)
    if short:            # it hedges the net long the strategies leave, whichever coin that is in
        hedged += min(short['value'], max(0.0, net))
        lines = _add_hedge(lines, short, equity)
        coins, gross, net = _coins(lines), gross + short['value'], net - short['value']
    r: dict[str, Any] = dict(
        as_of=as_of, equity=equity, in_market=money(bool), waiting=money(lambda p: p == []),
        unknown=money(lambda p: p is None), cash=max(0.0, equity - sum(h.dollars for h in held)), gross=gross, net=net,
        leverage=gross / equity if equity > 0 else 0.0, hedged_share=2 * hedged / gross if gross > CENT else None,
        positions=lines, coins=coins, scenarios=_scenarios(net, hedged, equity) if gross > CENT else [])
    h = r['hedged_share']
    r['stance'] = (('unknown' if r['unknown'] > CENT else 'flat') if h is None else
                   'hedged' if h >= FULL else 'unhedged' if h < NONE else 'partly_hedged')
    r['summary'] = _summary(name, equity, r)
    r['hedging'] = _hedging(r, hedges, short, deciding)
    r['remaining'] = _remaining(r)
    days = limits.get('min_days')
    r['controls'] = [
        f'Traders drop a strategy at the next daily close once it has fallen {limits["strategy_drawdown"]:.0%} from its '
        'peak, or sooner where a directive sets a tighter limit.']
    if days:
        r['controls'].append(f'Traders hold only strategies with at least {days} days of forward paper results. Money '
                             'they do not place stays in cash.')
    r['limits'] = _limits(r, equity, peak, limits, deciding)
    return r
