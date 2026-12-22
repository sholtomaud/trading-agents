"""The traders' own risk decisions: hold, hedge or cut at each daily close. Pure functions, no I/O.

The agents make these decisions; nobody is asked. The CEO sets the limits ([risk] in the .ini, tightened
by directives) and reads what was decided and why. At each close every trader looks at its own fall
from its peak, or its floor's when that is further along, as a share of the drawdown limit:

    under half the limit     hold: positions stay as its style chose them
    half, three quarters     take 25%, then 50%, of the risk off
    at or past the limit     keep a quarter, and only while its strategies are making money; else cash

There are two ways to take risk off. Selling part of the holdings (cut) always works. Shorting BTC futures
against them (hedge) keeps what the strategies earn beyond the market, so it is worth its cost only when
they move with BTC (R2 at least MIN_R2 over 30 days), have beaten that move by more than the hedge costs,
and the trader is known to be net long at this close. A hedge never exceeds the net long position, and
positions are always kept under the leverage limit.

Decisions use results up to their close only and count from the next day. They begin at `since`, the first
close after the server first ran with them, so they never rewrite an earlier result. A hedge is resized
only at a close: a strategy that trades in between changes what it covers.

What a hedge earns is the opposite of the BTC buy-and-hold curve the engines already produce. Costs are never
flattered: every change pays the lab's fee and slippage, and the short is charged funding every day
at Binance's base rate, though a short usually earns it (AGENTS.md, "Costs are not optional").
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from .lab.types import Costs

SYMBOL = 'BTCUSDT'          # what a hedge shorts
COST = Costs().fee + Costs().slippage     # per dollar traded
FUNDING = 3 * 0.0001        # a day, per dollar short: 0.01% every eight hours
START = 0.5                 # share of the limit at which risk starts coming off
STEPS = ((1.0, 0.25), (0.75, 0.5), (START, 0.75))    # share of the limit used: share of the risk kept
MIN_R2 = 0.5
MIN_DAYS = 10               # days of returns before the link to BTC is measured
HEDGE_DAYS = 7              # a hedge must have paid for opening, closing and this much funding
DEADBAND = 0.05             # a hedge within this of its target is left alone


@dataclass(frozen=True)
class RiskCalls:
    """What the book needs to let traders decide."""
    since: dt.date          # the first fund day at whose close they decide
    drawdown: float         # [risk] max_floor_drawdown
    leverage: float         # [risk] max_gross_leverage


@dataclass
class Readings:
    """What one trader sees at a close. Shares are of its own equity."""
    invested: float                 # in strategies, before this decision
    own_fall: float                 # from its peak
    floor_fall: float
    drawdown_limit: float
    gross: float | None             # positions held through its strategies; None when any is unknown
    net: float | None
    leverage_limit: float
    beta: float | None              # of what it would hold, on BTC, over 30 days
    r2: float | None
    edge: float | None              # what that earned beyond beta x BTC
    recent: float                   # its return over the last 14 days
    prev_hedge: float = 0.0


@dataclass
class Call:
    action: str                     # 'hold' | 'hedge' | 'cut'
    kept: float                     # share of the style's choice it holds
    hedge: float                    # BTC short, as a share of its equity
    reason: str


def _p(x: float) -> str:
    return f'{x * 100:.1f}%'.replace('-', '\u2212')


def decide(r: Readings) -> Call:
    own = r.own_fall >= r.floor_fall
    fall = max(r.own_fall, r.floor_fall)
    used = fall / r.drawdown_limit
    where = f'{"It" if own else "Its floor"} is {_p(fall)} below {"its" if own else "the floor's"} peak'
    limit = f'the {r.drawdown_limit * 100:g}% limit'
    if r.invested <= 0:
        return Call('hold', 1.0, 0.0, 'It holds only cash, so there is no risk to take off.')
    kept = next((k for at, k in STEPS if used >= at - 1e-9), 1.0)
    room = min(1.0, r.leverage_limit / r.gross) if r.gross else 1.0
    if kept == 1.0:
        if room < 1.0:
            return Call('cut', room, 0.0, f'Its positions came to {r.gross:.2f}\u00d7 its money, over the '
                                          f'{r.leverage_limit:g}\u00d7 limit, so it sells down to the limit.')
        return Call('hold', 1.0, 0.0, f'{where}, less than half of {limit}, so it keeps its positions.')
    if used >= 1 - 1e-9:
        if r.recent <= 0:
            return Call('cut', 0.0, 0.0, f'{where}, past {limit}, and its strategies are not making money, so it moves '
                                         'to cash until they do.')
        kept = min(kept, room)
        return Call('cut', kept, 0.0, f'{where}, past {limit}. It keeps {kept:.0%} because its strategies made '
                                      f'{_p(r.recent)} over the last 14 days.')
    off = 1 - kept
    head = f'{where}, {used:.0%} of {limit}'
    if r.net is None or r.gross is None:
        why = 'it does not know every position it holds, so it cannot size a hedge'
    elif r.net <= 0:
        why = 'it is not net long, so a short would add risk'
    elif r.beta is None or r.r2 is None or r.edge is None:
        why = f'there are fewer than {MIN_DAYS} days to measure how it moves with BTC'
    elif r.beta <= 0 or r.r2 < MIN_R2:
        why = 'its results do not follow BTC closely enough for a BTC short to protect them'
    elif r.edge <= off * r.beta * (2 * COST + HEDGE_DAYS * FUNDING):
        why = 'its strategies have not beaten the market move they carry, so a hedge would only add cost'
    else:
        hedge = min(off * r.beta, r.net)
        if abs(hedge - r.prev_hedge) < DEADBAND and 0 < r.prev_hedge <= r.net:
            hedge = r.prev_hedge
        if r.gross + hedge <= r.leverage_limit + 1e-9:
            return Call('hedge', 1.0, hedge, f'{head}. Its strategies beat the market move they carry by {_p(r.edge)} over '
                                             f'30 days, so it keeps them and shorts BTC worth {hedge:.0%} of its money.')
        why = f'a hedge would take it over the {r.leverage_limit:g}\u00d7 leverage limit'
    kept = min(kept, room)
    return Call('cut', kept, 0.0, f'{head}. It sells down to {kept:.0%} of its positions rather than hedge: {why}.')


def rules(drawdown: float, leverage: float) -> list[str]:
    return [f'Under half of the {drawdown * 100:g}% fall limit, a trader holds what its strategies hold.',
            'From half the limit it takes a quarter of the risk off, and from three quarters it takes half off. It hedges '
            'with a BTC short if its strategies are beating the market, and sells otherwise.',
            'Past the limit it keeps at most a quarter, and only while its strategies are making money. Otherwise it goes to '
            'cash.',
            f'It never keeps positions worth more than {leverage:g}\u00d7 its money, where its positions are known.',
            'Each trader decides once a day, at the close. Directives that tighten a limit apply from the next close.']
