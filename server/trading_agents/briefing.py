"""The fund in plain words: what it holds now, what it last decided, why it is quiet, how it is doing and how
fresh that is. Served with GET /api/fund and shown at the top of the CEO page and Home.

Pure: everything comes from the book. Where a sentence rests on an inference it says so: a strategy whose
forward equity has not moved for FLAT_DAYS marked days is described as out of the market, because the pool
records each strategy's equity, not its positions.
"""
from __future__ import annotations

import datetime as dt
from typing import Any


FLAT_DAYS = 3            # marked days without a move before a strategy counts as out of the market
QUIET_SHARE = 0.5        # below this share in the market, the briefing explains why the fund is quiet
MINUS = '\u2212'


def _usd(x: float) -> str:
    s = f'${abs(x):,.0f}'
    return (MINUS + s) if round(x) < 0 else s


def _pct(x: float, digits: int = 0) -> str:
    return f'{x * 100:.{digits}f}%'


def _signed_pct(x: float, digits: int = 1) -> str:
    return f'{x * 100:+.{digits}f}%'.replace('-', MINUS)


def _date(d: Any) -> dt.date:
    return d if isinstance(d, dt.date) else dt.date.fromisoformat(str(d))


def _long_date(d: dt.date) -> str:
    return f'{d:%b} {d.day}, {d.year}'


def _flat(equity: list) -> bool | None:
    """True when the last FLAT_DAYS marks did not move; None without enough marks to tell."""
    v = [float(p[1]) for p in equity[-(FLAT_DAYS + 1):]]
    if len(v) < 2:
        return None
    ref = abs(v[-1]) or 1.0
    return all(abs(x - v[-1]) <= 1e-9 * ref for x in v)


def holdings(book) -> list[dict]:
    """Each strategy the traders hold now: its floor, the dollars on it and whether it is in the market."""
    out: dict[str, dict] = {}
    for fl in book.floors.values():
        for tr in fl.traders:
            if not tr.get('sleeve'):
                continue
            sleeve = float(tr['sleeve'][-1])
            for s, w in tr['weights'].items():
                if w <= 0:
                    continue
                r = fl.records[s]
                x = out.setdefault(r.id, dict(id=r.id, name=r.name, floor=fl.id, usd=0.0, flat=_flat(r.equity)))
                x['usd'] += sleeve * w
    return sorted(out.values(), key=lambda x: (-x['usd'], x['id']))


def btc_benchmark(book) -> list[tuple[dt.date, float]]:
    """The longest BTC buy-and-hold curve among the pool's BTC-only strategies (the CEO's benchmark)."""
    best = None
    for x in book.strategies():
        b = x.get('benchmark') or {}
        if list(x.get('symbols') or []) == ['BTCUSDT'] and b.get('equity'):
            if best is None or len(b['equity']) > len(best):
                best = b['equity']
    return [(_date(d), float(v)) for d, v in best or []]


def _names(xs: list[dict], limit: int = 3) -> str:
    names = [x['name'] for x in xs[:limit]]
    more = len(xs) - limit
    if more > 0:
        names.append(f'{more} more')
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


MEANINGFUL = ('strategy_ranked', 'strategy_probation', 'strategy_retired', 'rebalanced')


def _last_change(book) -> dict | None:
    """The newest decision: a strategy ranking, going on probation or retiring, or a trader rebalancing;
    a supervisor's capital split only when nothing else has happened."""
    hs = book.happenings()
    xs = [h for h in hs if h['kind'] in MEANINGFUL] or [h for h in hs if h['kind'] == 'capital_split']
    if not xs:
        return None
    latest = max(_date(h['date']) for h in xs)
    today = [h for h in xs if _date(h['date']) == latest]
    first = sorted(today, key=lambda h: (h['kind'] == 'rebalanced', h['key']))[0]
    more = len(today) - 1
    tail = f' {more} other decision{"s" if more != 1 else ""} that day are in Events.' if more else ''
    return dict(key='last_change', title='Last decision',
                text=f'{_long_date(latest)}: {first["message"]}{tail}', link='/events')


def _cash_reasons(book) -> list[str]:
    """Why traders holding nothing are in cash, in their own words, most common first."""
    count: dict[str, int] = {}
    for fl in book.floors.values():
        for tr in fl.traders:
            if tr['weights'] or not tr['rebalances']:
                continue
            why = (tr['rebalances'][-1][2] or '').removeprefix('Holding cash: ').strip()
            if why:
                count[why] = count.get(why, 0) + 1
    return [k for k, _ in sorted(count.items(), key=lambda kv: (-kv[1], kv[0]))]


def _from_risks(risks: dict[str, dict], now: float) -> tuple[str, float, str]:
    """Where the money is, from each floor's positions (exposure.py): the text, the share in positions and
    the floor to link to."""
    total = lambda k: sum(float(r.get(k) or 0.0) for r in risks.values())  # noqa: E731
    in_market, waiting, cash, unknown = total('in_market'), total('waiting'), total('cash'), total('unknown')
    share = in_market / now if now > 0 else 0.0
    parts = []
    if in_market >= 0.5:
        parts.append(f'{_pct(share)} of the fund ({_usd(in_market)}) is in positions')
    if waiting >= 0.5:
        parts.append(f'{_usd(waiting)} is with strategies waiting for a signal')
    if cash >= 0.5:
        parts.append(f'{_usd(cash)} is with no strategy')
    if unknown >= 0.5:
        parts.append(f'{_usd(unknown)} is with strategies whose positions are not known yet')
    head = ('; '.join(parts) + '.') if parts else f'All {_usd(now)} of the fund is in cash.'
    head = head[0].upper() + head[1:]
    busiest = max(risks, key=lambda f: (float(risks[f].get('in_market') or 0.0), f == 'directional'))
    if in_market < 0.5 and unknown < 0.5:
        rest = (f': {_usd(waiting)} with strategies waiting for a signal and {_usd(cash)} with no strategy.'
                if waiting >= 0.5 else '; no trader has given it to a strategy.')
        return f'All {_usd(now)} of the fund is in cash, so price moves cannot change it today' + rest, 0.0, \
            f'/floors/{busiest}'
    floors = ' '.join(r['summary'] for r in risks.values() if r.get('summary'))
    return (head + (' ' + floors if floors else '')), share, f'/floors/{busiest}'


def briefing(book, judge_days: int, risks: dict[str, dict] | None = None) -> dict:
    eq = book.fund_equity()
    capital = sum(fl.capital for fl in book.floors.values())
    if not eq:
        return dict(as_of=None, summary='The fund has no marked day yet: no strategy has finished a forward paper '
                                        'day, so there is nothing to report.',
                    days=0, judge_days=judge_days, in_market_share=None, lines=[])
    as_of, now = eq[-1][0], float(eq[-1][1])
    days = len(eq) - 1
    held = holdings(book)
    allocated = sum(x['usd'] for x in held)
    moving = [x for x in held if x['flat'] is False]
    idle = [x for x in held if x['flat'] is not False]
    in_market = sum(x['usd'] for x in moving)
    share = in_market / now if now > 0 else 0.0
    unallocated = max(now - allocated, 0.0)
    idle_usd = sum(x['usd'] for x in idle)

    lines = []
    # where the money is
    link = '/floors/directional'
    if not held:
        where = f'All {_usd(now)} of the fund is in cash: no trader holds a strategy yet.'
    elif not moving:
        where = (f'All {_usd(now)} of the fund is effectively in cash. Traders hold {_names(idle)}, but none has '
                 f'moved in the last {FLAT_DAYS} days, so each is out of the market right now.')
    else:
        where = f'{_pct(share)} of the fund ({_usd(in_market)}) is in the market, in {_names(moving)}. '
        rest = []
        if unallocated >= 0.5:
            rest.append(f'{_usd(unallocated)} is not given to any strategy')
        if idle_usd >= 0.5:
            rest.append(f'{_usd(idle_usd)} is with {_names(idle)}, out of the market right now (no move in '
                        f'{FLAT_DAYS} days)')
        where += ('The rest is cash: ' + '; '.join(rest) + '.') if rest else 'Nothing is idle.'
    if risks:
        where, share, link = _from_risks(risks, now)
    lines.append(dict(key='position', title='Where the money is', text=where, link=link))

    last = _last_change(book)
    if last:
        lines.append(last)

    # why it is quiet
    bench = dict(btc_benchmark(book))
    d0 = eq[0][0]
    btc = None
    if days and d0 in bench and as_of in bench and bench[d0] > 0:
        btc = bench[as_of] / bench[d0] - 1
    if share < QUIET_SHARE:
        parts = []
        reasons = _cash_reasons(book)
        if reasons:
            r = reasons[0]
            parts.append('Traders holding cash say: ' + r[0].lower() + r[1:] + (' ' if r.endswith('.') else '. '))
        if idle:
            parts.append(f'{_names(idle)} {"is" if len(idle) == 1 else "are"} held but waiting for a signal. ')
        if unallocated >= 0.5 and not reasons:
            parts.append('Money not given to a strategy stays in cash. ')
        why = ''.join(parts).strip() or 'Most of the fund is in cash.'
        if btc is not None:
            why += (f' Over the same {days} days BTC moved {_signed_pct(btc)}. Sitting in cash '
                    + ('avoided that fall' if btc < 0 else 'missed that rise')
                    + ', which says nothing yet about skill.')
        lines.append(dict(key='why_quiet', title='Why it is quiet', text=why, link='/strategies'))

    # how it is doing
    ret = now / capital - 1 if capital > 0 else 0.0
    pnl = now - capital
    verb = 'up' if pnl >= 0.5 else 'down' if pnl <= -0.5 else 'flat at'
    head = (f'After {days} day{"s" if days != 1 else ""} of paper trading the fund is {verb} '
            + (f'{_usd(abs(pnl))} ({_signed_pct(ret, 2)}) on {_usd(capital)} of paper capital.'
               if verb != 'flat at' else f'{_usd(capital)} of paper capital.'))
    if days < judge_days:
        how = (head + f' That is too short to judge: risk-adjusted numbers such as Sharpe mean something after '
               f'about {judge_days} days ({judge_days - days} to go). Until then they swing on a few days\' noise.')
    else:
        stats = book.fund()['forward']
        sh = stats.get('sharpe')
        how = head + (f' Forward Sharpe {sh:.2f} over {days} days.'.replace('-', MINUS) if sh is not None else '')
    if btc is not None and share >= QUIET_SHARE:
        how += f' BTC buy-and-hold over the same days: {_signed_pct(btc)}.'
    lines.append(dict(key='results', title='How it is doing', text=how, link='/'))

    # how fresh
    lines.append(dict(key='freshness', title='How fresh this is',
                      text=(f'These results are marked to the close of {_long_date(as_of)} (UTC); a day is added once '
                            'Binance publishes its close, usually the next morning. Strategies trade at their own pace '
                            'in between: the live strip, when the server has a price feed, estimates the fund at '
                            'current prices.'), link='/events'))

    summary = (f'Paper fund, day {days}: '
               + (f'{_pct(share)} in the market, the rest in cash' if share > 0.005 else 'all in cash')
               + f'; {verb} ' + (f'{_usd(abs(pnl))} since it started.' if verb != 'flat at' else 'its starting capital.'))
    return dict(as_of=as_of, summary=summary, days=days, judge_days=judge_days, in_market_share=share, lines=lines)
