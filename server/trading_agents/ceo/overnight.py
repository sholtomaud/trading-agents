"""Can the CEO go to sleep? Pure functions, no I/O.

One verdict, then the checks behind it, the worst plausible night, what happened in the last 12 hours and the
series for the charts. The verdict is the worst check's fix, or "Safe to sleep" with the one condition the page
cannot see from inside: the machine it runs on staying awake and online.

What protects the fund overnight is said as it is: the traders' hold, hedge or cut decisions (risk_calls.py) are
made at each daily close, and between closes only each strategy's own rules act, at its own pace. The worst
plausible night is BTC repeating its worst day in the record on what the fund holds now: arithmetic on the
positions, not a forecast.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from .owner import _date, _usd

MINUS = '\u2212'
RECAP_HOURS = 12
RANK = {'ok': 0, 'info': 0, 'warn': 1, 'bad': 2}
LOCAL = ('127.0.0.1', 'localhost', '::1')
RESPONSE = ('At the next daily close each trader looks at its fall from peak: at half the limit it takes 25% of '
            'its risk off, at three quarters 50%, and at the limit it keeps a quarter only while its strategies are '
            'making money, otherwise cash. Until that close only each strategy\'s own rules act, at its own pace.')


@dataclass(kw_only=True)
class Night:
    now: dt.datetime
    host: str                                  # what the server listens on
    feed: str                                  # 'ok' | 'lagging' | 'down'
    prices_live: bool                          # a live price arrived in the last minutes
    feed_kind: str = 'binance'                 # [feed] kind: 'none' is no live feed at all
    desk: list[dict] | None                    # live desk states; None: the desk is off
    nav_series: list[tuple[dt.date, float]]    # fund value after costs and owner money, oldest first
    btc: list[tuple[dt.date, float]]           # BTC buy-and-hold, any scale
    limit: float                               # the fund's drawdown limit, 0..1
    warn: float = 0.5                          # share of the limit that warns
    critical: float = 0.75
    net: float | None = 0.0                    # longs minus shorts across the fund, USD; None unknown
    top_up: tuple[float, dt.date | None] = (0.0, None)
    alerts: list[dict] = field(default_factory=list)   # open alerts: level, message
    events: list[dict] = field(default_factory=list)   # ts, kind, message
    markets: list[str] = field(default_factory=lambda: ['Binance'])


def _pct(x: float) -> str:
    s = f'{abs(x):.1%}'
    return (MINUS if x < 0 else '+') + s


def _check(key: str, label: str, status: str, text: str, fix: str | None = None) -> dict:
    return dict(key=key, label=label, status=status, text=text, fix=fix)


def _host(n: Night) -> dict:
    where = (f'This computer ({n.host})' if n.host in LOCAL else f'The machine serving this page ({n.host})')
    traded = ' and '.join(n.markets) or 'no market'
    return _check('host', 'Where it runs', 'info',
                  f'{where}. If it sleeps, loses power or goes offline, every strategy stops until it is back, and '
                  f'nothing watches the fund meanwhile. It trades on {traded} only, which never closes; the '
                  'stock-exchange clocks in the header are for reference.')


def _prices(n: Night) -> dict:
    if n.feed == 'down':
        return _check('prices', 'Prices', 'bad', 'The price feed is down: strategies cannot see the market.',
                      'Fix tonight: the price feed is down, so no strategy can decide.')
    if n.feed_kind == 'none':
        return _check('prices', 'Prices', 'warn', 'No live price feed is set up, so nothing sees prices between '
                      'daily closes.', 'Set up a live price feed ([feed] kind in the settings file) so strategies see '
                      'prices overnight.')
    if n.feed == 'lagging' or not n.prices_live:
        return _check('prices', 'Prices', 'warn', 'Prices are arriving late or not at all right now.',
                      'Check the price feed: prices are late, so decisions may be late too.')
    return _check('prices', 'Prices', 'ok', 'Live prices are arriving.')


def _strategies(n: Night) -> dict:
    if n.desk is None:
        return _check('strategies', 'Strategies', 'warn',
                      'The live desk is off, so strategies decide once a day from the archive: nothing trades '
                      'overnight.', 'Turn the live desk on ([desk] enabled in the settings file) so strategies '
                      'trade overnight.')
    if not n.desk:
        return _check('strategies', 'Strategies', 'warn', 'No strategy is on the live desk yet.',
                      'No strategy is on the live desk yet, so nothing trades overnight.')
    late = [x for x in n.desk if x.get('late')]
    stuck = [x for x in n.desk if x.get('status') == 'waiting']
    if late:
        names = ', '.join(x['name'] for x in late[:3])
        return _check('strategies', 'Strategies', 'warn', f'{len(late)} of {len(n.desk)} are overdue ({names}).',
                      f'{len(late)} {"strategy is" if len(late) == 1 else "strategies are"} overdue for a decision: '
                      'their prices have not arrived.')
    upcoming = sorted(x['next_decision_at'] for x in n.desk if x.get('next_decision_at'))
    text = f'All {len(n.desk)} on schedule.'
    if stuck:
        text = f'{len(n.desk) - len(stuck)} of {len(n.desk)} on schedule; {len(stuck)} still loading prices.'
    if upcoming:
        h = (upcoming[0] - n.now).total_seconds() / 3600
        text += f' Next decision in {max(h, 0):.0f} hours.' if h >= 1.5 else ' Next decision within the hour.'
    return _check('strategies', 'Strategies', 'ok', text)


def _fall(n: Night) -> tuple[float, float, float] | None:
    nav = [v for _, v in n.nav_series]
    if not nav:
        return None
    peak = max(nav)
    return (max(0.0, 1 - nav[-1] / peak) if peak > 0 else 0.0), peak, nav[-1]


def _btc_days(n: Night) -> tuple[float, float] | None:
    vs = [v for _, v in n.btc]
    moves = [b / a - 1 for a, b in zip(vs, vs[1:]) if a > 0]
    return (min(moves), max(moves)) if moves else None


def _worst(n: Night) -> dict:
    f, b = _fall(n), _btc_days(n)
    room = (f[2] - f[1] * (1 - n.limit)) if f else None
    if n.net is None:
        return dict(loss=None, share=None, room=room, btc_move=None, response=RESPONSE,
                    text='Some positions are not known, so the worst night cannot be worked out.')
    if abs(n.net) < 0.5:
        return dict(loss=0.0, share=0.0, room=room, btc_move=None, response=RESPONSE,
                    text='The fund is in cash, so a price move overnight cannot change it.')
    if b is None:
        return dict(loss=None, share=None, room=room, btc_move=None, response=RESPONSE,
                    text='There is no BTC history yet to size a bad night.')
    move = b[0] if n.net > 0 else b[1]
    loss = abs(n.net * move)
    side = 'long' if n.net > 0 else 'short'
    text = (f'The fund is {_usd(abs(n.net))} net {side}. If BTC repeats its worst day on record ({_pct(move)}), it '
            f'loses about {_usd(loss)}')
    if room is not None:
        text += (f', {loss / room:.0%} of the {_usd(room)} left before the {n.limit:.0%} limit.' if room > 0
                 else f'; it is already at the {n.limit:.0%} limit.')
    else:
        text += '.'
    return dict(loss=loss, share=(loss / f[2]) if f and f[2] > 0 else None, room=room, btc_move=move,
                text=text, response=RESPONSE)


def _limit(n: Night, w: dict) -> dict:
    f = _fall(n)
    if f is None:
        return _check('limit', 'Loss limit', 'info', 'No day has been marked yet.')
    ratio = f[0] / n.limit if n.limit > 0 else 0.0
    text = f'{f[0]:.1%} below its peak of {_usd(f[1])}: {ratio:.0%} of the {n.limit:.0%} limit.'
    if ratio >= 1:
        return _check('limit', 'Loss limit', 'bad', text, f'The fund is at its {n.limit:.0%} loss limit; the traders '
                      'cut risk at the next daily close.')
    over = w.get('loss') is not None and w.get('room') is not None and w['loss'] > w['room']
    if ratio >= n.critical or over:
        return _check('limit', 'Loss limit', 'warn', text + (' A bad night would cross it.' if over else ''),
                      'A bad BTC night would take the fund past its loss limit before the next daily close.' if over
                      else f'The fund is {ratio:.0%} of the way to its loss limit.')
    if ratio >= n.warn:
        return _check('limit', 'Loss limit', 'warn', text, f'The fund is {ratio:.0%} of the way to its loss limit.')
    return _check('limit', 'Loss limit', 'ok', text)


def _money(n: Night) -> dict:
    usd, when = n.top_up
    if usd < 0.5 or when is None:
        return _check('money', 'Money', 'ok', 'Enough cash for its costs and reserve for the next 12 months.')
    if when <= n.now.date():
        return _check('money', 'Money', 'bad', f'Below its reserve now: about {_usd(usd)} short.',
                      f'Put about {_usd(usd)} into the fund: it is below its cash reserve now.')
    soon = (when - n.now.date()).days <= 31
    return _check('money', 'Money', 'warn' if soon else 'ok', f'Needs about {_usd(usd)} by {_date(when)}.',
                  f'Put about {_usd(usd)} into the fund by {_date(when)}.' if soon else None)


def _alerts(n: Night) -> dict:
    crit = [a for a in n.alerts if a.get('level') == 'critical']
    if crit:
        return _check('alerts', 'Alerts', 'bad', f'{len(crit)} critical: {crit[0]["message"]}.',
                      f'Critical alert: {crit[0]["message"]}.')
    if n.alerts:
        return _check('alerts', 'Alerts', 'warn', f'{len(n.alerts)} open: {n.alerts[0]["message"]}.',
                      f'Open alert: {n.alerts[0]["message"]}.')
    return _check('alerts', 'Alerts', 'ok', 'None open.')


def _recap(n: Night) -> dict:
    since = n.now - dt.timedelta(hours=RECAP_HOURS)
    evs = sorted((e for e in n.events if e['ts'] > since), key=lambda e: e['ts'], reverse=True)
    if not evs:
        text = f'Nothing happened in the last {RECAP_HOURS} hours: no trade, risk decision or alert.'
    else:
        opened = sum(1 for e in evs if e['kind'] == 'position_opened')
        closed = sum(1 for e in evs if e['kind'] == 'position_closed')
        calls = sum(1 for e in evs if e['kind'] == 'risk_call')
        alerts = sum(1 for e in evs if e['kind'] == 'alert_raised')
        parts = [f'{x} {w}' for x, w in ((opened, 'opened'), (closed, 'closed'), (calls, 'risk decisions'),
                                          (alerts, 'alerts raised')) if x]
        text = (f'{len(evs)} event{"s" if len(evs) != 1 else ""} in the last {RECAP_HOURS} hours'
                + (f': {", ".join(parts)}.' if parts else '.'))
    return dict(since=since, text=text, events=[dict(ts=e['ts'], kind=e['kind'], message=e['message'])
                                                for e in evs[:8]])


def _series(n: Night) -> tuple[list[dict], list[dict]]:
    btc = dict(n.btc)
    start = n.nav_series[0] if n.nav_series else None
    b0 = btc.get(start[0]) if start else None
    value, fall, peak = [], [], 0.0
    for d, v in n.nav_series:
        b = btc.get(d)
        value.append(dict(date=d, fund=v, btc=(start[1] * b / b0) if b0 and b is not None else None))
        peak = max(peak, v)
        fall.append(dict(date=d, fall=max(0.0, 1 - v / peak) if peak > 0 else 0.0))
    return value, fall


def overnight(n: Night) -> dict:
    worst = _worst(n)
    checks = [_host(n), _prices(n), _strategies(n), _limit(n, worst), _money(n), _alerts(n)]
    top = max(checks, key=lambda c: RANK[c['status']])
    status = 'ok' if RANK[top['status']] == 0 else top['status']
    text = top['fix'] if status != 'ok' and top['fix'] else \
        'Safe to sleep, as long as this computer stays awake and online.'
    value, fall = _series(n)
    return dict(at=n.now, as_of=n.nav_series[-1][0] if n.nav_series else None,
                verdict=dict(status=status, text=text), checks=checks, worst=worst, recap=_recap(n),
                value=value, drawdown=fall, limit=n.limit)
