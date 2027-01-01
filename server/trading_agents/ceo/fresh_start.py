"""Starting the fund again with new amounts, from a day the owner picks (GET and POST /api/fund/start).

The fund is computed, never stored: fund.py replays the traders over the strategies' forward results. So starting
again is one more row in the CEO's file (store.py, `fund_starts`) with each floor's capital and the day it counts
from. Every figure follows: floors, traders, treasury, runway and headline. Nothing is deleted. The row also keeps
the fund it replaces as it stood, with its daily value, because later code or data may replay it differently.

What starts over: the money, the costs charged to it, owner money, the runway forecasts, trends and open alerts.
What does not: strategies' forward records and ranks (evidence about the strategies), directives, settings and the
event log.

Callers hold the CEO service's lock.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from .store import iso


def _usd(x: float) -> str:
    return f'${x:,.2f}'.removesuffix('.00')


def state(ceo: Any) -> dict:
    book, form = ceo.ctx.fund.book(), ceo.ctx.form
    cap = {f: fl.capital for f, fl in book.floors.items()}
    rows = ceo.store.starts() if ceo._opened() else []
    return dict(directional=cap['directional'], market_neutral=cap['market_neutral'], total=sum(cap.values()),
                start=book.start, reset_at=form.begun['ts'] if form.begun else None, earliest=book.first_day,
                latest=book.last_day, earlier=[dict(r['replaced'], replaced_at=r['ts']) for r in reversed(rows)])


def start_again(ceo: Any, directional: float, market_neutral: float, start: dt.date | None) -> dict:
    book, now = ceo.ctx.fund.book(), ceo.clock()
    first, last = book.first_day, book.last_day
    if first is None:
        raise ValueError('The fund has no marked day yet, so there is nothing to start again from')
    start = start or last
    if not first <= start <= last:
        raise ValueError(f'Pick a start date from {first} to {last}')
    t = ceo.calc()
    capital = sum(fl.capital for fl in book.floors.values())
    owner = t.owner_in - t.owner_out
    ceo.store.add_start(now, start, last, directional, market_neutral, dict(
        start=book.start, end=t.as_of, capital=capital, owner_money=owner, worth=round(t.nav, 2),
        change=round(t.nav - capital - owner, 2), floors={f: fl.capital for f, fl in book.floors.items()},
        daily=[[d.isoformat(), round(v, 2)] for d, v in t.nav_series]))
    ceo.ctx.form.reload()
    # Open alerts and breaches describe the fund that ended; whatever still holds is raised again below.
    for table in ('alerts', 'breaches'):
        ceo.store.execute(f'UPDATE {table} SET cleared_at = ? WHERE cleared_at IS NULL', (iso(now),))
    ceo._event('settings_changed', f'The fund was started again with {_usd(directional + market_neutral)} '
               f'({_usd(directional)} Directional, {_usd(market_neutral)} Market-neutral), counted from the close of '
               f'{start}. The fund before it ended at {_usd(t.nav)}.', now)
    ceo.maybe_forecast(force=True)
    ceo.check()
    return state(ceo)
