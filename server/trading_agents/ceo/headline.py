"""The CEO's headline: five indicators and their alerts (docs/ceo-plan.md, work package 19).

`indicators` is pure: it turns the treasury, the latest runway forecast, the BTC buy-and-hold curve, the
drawdown limit and the directives into the five Indicator dicts, in the plan's order, with a status
from the [ceo] thresholds and a trend against the previous day's snapshot. With no data an indicator
says `unknown` and why; nothing is filled in.

`update_alerts` keeps one open alert per indicator in warn or critical: raised when the indicator
enters that level, replaced when the level changes and cleared when it leaves. Critical alerts are on
the headline the moment they are raised (Beer's algedonic channel).
"""
from __future__ import annotations

import datetime as dt
import math

import numpy as np

from ..config import CeoSettings
from .store import CeoStore, iso, parse_ts

YEAR = 365
ORDER = ('runway', 'net_cash_flow', 'drawdown', 'return_vs_benchmark', 'directives')
LABELS = {'runway': 'Runway', 'net_cash_flow': 'Net cash flow, 30 days', 'drawdown': 'Drawdown against the limit',
          'return_vs_benchmark': 'Return after costs vs benchmark', 'directives': 'Directive compliance'}
LINKS = {'runway': '/ceo/runway', 'net_cash_flow': '/ceo/treasury', 'drawdown': '/', 'return_vs_benchmark': '/',
         'directives': '/ceo/directives'}
BETTER = {'runway': 'up', 'net_cash_flow': 'up', 'drawdown': 'down', 'return_vs_benchmark': 'up', 'directives': 'down'}
MINUS = '\u2212'


def _usd(x: float) -> str:
    s = f'${abs(x):,.0f}'
    return (MINUS + s) if x < -0.5 else s


def _signed_pct(x: float, digits: int = 1) -> str:
    return f'{x * 100:+.{digits}f}%'.replace('-', MINUS)


def _months(x: float | None, horizon: int) -> str:
    return f'more than {horizon}' if x is None else f'{x:.0f}'


def _ind(key: str, value, value_text: str, detail: str, status: str, paper: bool = True,
         status_text: str | None = None) -> dict:
    return dict(key=key, label=LABELS[key], value=value, value_text=value_text, detail=detail, status=status,
                status_text=status_text, trend=None, better=BETTER[key], paper=paper, glossary=key, link=LINKS[key])


NO_COSTS = 'Costs not set'


def _runway(t, f: dict | None, s: CeoSettings) -> dict:
    if f is None:
        return _ind('runway', None, 'Not forecast yet', 'The first forecast runs at startup and after each daily mark.',
                    'unknown')
    h = f['horizon_months']
    med = f['median_months']
    text = f'More than {h} months' if med is None else (
        f'{med:.0f} months ({_months(f["p10_months"], h)} to {_months(f["p90_months"], h)})')
    detail = (f'{f["p_close_12m"]:.0%} chance of closing within 12 months; {f["evidence_days"]} forward paper days '
              'behind the forecast.')
    if not t.configured:
        return _ind('runway', med, NO_COSTS, 'No monthly costs (people, hosting, data) are entered in the server\'s '
                    '[costs] settings, so there is nothing to run out of money on and no runway to show. It appears '
                    'once they are entered.', 'unknown', status_text='Needs costs')
    p = f['p_close_12m']
    if p > s.p_close_12m_critical or (med is not None and med < s.runway_critical_months):
        status = 'critical'
    elif p > s.p_close_12m_warn or (med is not None and med < s.runway_warn_months):
        status = 'warn'
    else:
        status = 'ok'
    return _ind('runway', med, text, detail, status)


def _cash_flow(t, s: CeoSettings) -> dict:
    if t.as_of is None:
        return _ind('net_cash_flow', None, 'No days yet', 'No forward paper day has been marked yet.', 'unknown')
    doc = t.api()
    net = doc['net_cash_flow_30d']
    detail = f'Income {_usd(doc["income_30d"])} (paper) minus costs {_usd(doc["costs_30d"])} (real or configured).'
    if not t.configured:
        inc = doc['income_30d']
        verb = 'made' if inc >= 0.5 else 'lost' if inc <= -0.5 else 'made'
        return _ind('net_cash_flow', net, NO_COSTS,
                    f'In the last 30 days paper trading {verb} {_usd(abs(inc))}. With no costs entered in [costs], '
                    'that is not a cash flow: there is nothing yet to pay.', 'unknown', status_text='Needs costs')
    k = s.negative_cash_flow_months
    periods = t.net_by_period(k)
    if len(periods) >= k and all(x < 0 for x in periods):
        status = 'critical'
        detail += f' Negative {k} 30-day periods running.'
    elif net < 0:
        status = 'warn'
    else:
        status = 'ok'
    return _ind('net_cash_flow', net, _usd(net), detail, status)


def _drawdown(t, limit: float, s: CeoSettings) -> dict:
    nav = [v for _, v in t.nav_series]
    if not nav:
        return _ind('drawdown', None, 'No marks yet', 'No forward paper day has been marked yet.', 'unknown')
    hwm = max(nav)
    if hwm <= 0:
        return _ind('drawdown', None, 'Unknown', 'NAV has never been above zero.', 'unknown')
    dd = max(0.0, 1 - nav[-1] / hwm)
    ratio = dd / limit
    status = 'critical' if ratio >= s.drawdown_critical else 'warn' if ratio >= s.drawdown_warn else 'ok'
    return _ind('drawdown', ratio, f'{ratio:.0%} of the {limit:.0%} limit',
                f'NAV is {dd:.1%} below its high-water mark of {_usd(hwm)}.', status)


def _benchmark(t, bench, s: CeoSettings, min_days: int, judge_days: int | None = None) -> dict:
    nav = t.nav_series
    if len(nav) < 2:
        return _ind('return_vs_benchmark', None, 'No returns yet', 'Needs two marked days.', 'unknown')
    if not bench:
        return _ind('return_vs_benchmark', None, 'No benchmark', 'No BTC buy-and-hold curve to compare with.',
                    'unknown')
    b = dict(bench)
    as_of = nav[-1][0]
    window = [(d, v) for d, v in nav if d >= as_of - dt.timedelta(days=s.benchmark_days) and d in b]
    if len(window) < 2 or nav[-1][0] not in b or window[0][1] <= 0:
        return _ind('return_vs_benchmark', None, 'No overlap', 'The benchmark does not cover the fund\'s latest days.',
                    'unknown')
    (d0, v0), (d1, v1) = window[0], window[-1]
    fund = v1 / v0 - 1
    bm = b[d1] / b[d0] - 1
    excess = (fund - bm) * 100
    days = (d1 - d0).days
    since = nav[-1][1] / nav[0][1] - 1 if nav[0][1] > 0 else None
    v = np.array([x for _, x in nav], dtype=float)
    r = v[1:] / v[:-1] - 1 if (v[:-1] > 0).all() else np.array([])
    early = judge_days is not None and len(nav) - 1 < judge_days
    if early:
        sharpe = f'Sharpe not shown until {judge_days} days'
    elif len(r) >= min_days and r.std() > 1e-12:
        sharpe = f'Sharpe {r.mean() / r.std() * math.sqrt(YEAR):.2f}'.replace('-', MINUS)
    else:
        sharpe = f'Sharpe needs {min_days} days'
    detail = (f'Fund {_signed_pct(fund)} after costs vs BTC buy-and-hold {_signed_pct(bm)} over {days} days'
              + (f'; {_signed_pct(since)} since inception' if since is not None else '') + f'; {sharpe}.')
    value_text = f'Fund {_signed_pct(fund)} vs BTC {_signed_pct(bm)}'
    if early:
        detail = (f'Fund {_signed_pct(fund)} after costs, BTC buy-and-hold {_signed_pct(bm)}, over {days} days. Too '
                  f'early to call skill ({len(nav) - 1} of {judge_days} forward days): so far the gap mostly shows how '
                  'much the fund sat in cash.')
        return _ind('return_vs_benchmark', excess, value_text, detail, 'unknown', status_text='Too early')
    return _ind('return_vs_benchmark', excess, value_text, detail, 'warn' if excess < 0 else 'ok')


def _directives(directives: list[dict], breaches: list[dict]) -> dict:
    force = [d for d in directives if d.get('active') and d.get('enforced')]
    n = len(breaches)
    types = {d['id']: d['type'] for d in directives}
    if not force and not n:
        return _ind('directives', 0, 'None in force', 'No enforced directive is in force.', 'ok')
    text = f'{len(force)} in force, ' + ('none breached' if n == 0 else f'{n} breached')
    if n:
        detail = ' '.join(b['message'] for b in breaches[:3]) + (f' (+{n - 3} more)' if n > 3 else '')
    else:
        detail = 'Every enforced directive is being met.'
    status = ('critical' if any(types.get(b['directive_id']) == 'solvency' for b in breaches)
              else 'warn' if n else 'ok')
    return _ind('directives', n, text, detail, status)


def _trend_value(x: dict, horizon: int | None):
    if x['key'] == 'runway' and x['value'] is None and horizon and x['value_text'].startswith('More than'):
        return float(horizon)
    return x['value']


def indicators(t, forecast: dict | None, bench, drawdown_limit: float, directives: list[dict], breaches: list[dict],
               s: CeoSettings, previous: dict | None, min_days: int, judge_days: int | None = None) -> list[dict]:
    xs = [_runway(t, forecast, s), _cash_flow(t, s), _drawdown(t, drawdown_limit, s),
          _benchmark(t, bench, s, min_days, judge_days), _directives(directives, breaches)]
    h = forecast['horizon_months'] if forecast else None
    for x in xs:
        x['_trend_value'] = _trend_value(x, h)
        prev = (previous or {}).get(x['key'])
        cur = x['_trend_value']
        if prev is None or cur is None:
            x['trend'] = None
        else:
            diff = float(cur) - float(prev)
            x['trend'] = 'flat' if abs(diff) <= 1e-9 * max(1.0, abs(float(prev))) else ('up' if diff > 0 else 'down')
    for x in xs:
        x.pop('_trend_value')
    return xs


def snapshot(xs: list[dict]) -> dict:
    """The values the next day's trend arrows compare with (beyond the horizon counts as the horizon)."""
    out = {}
    for x in xs:
        v = x['value']
        if x['key'] == 'runway' and v is None and x['value_text'].startswith('More than'):
            v = float(x['value_text'].split()[2])
        out[x['key']] = v
    return out


# ------------------------------------------------------------------------------- alerts

def _alert(r) -> dict:
    return dict(id=r['id'], ts=parse_ts(r['ts']), level=r['level'], indicator=r['indicator'], message=r['message'],
                cleared_at=parse_ts(r['cleared_at']))


def alerts(store: CeoStore, open_only: bool = False, limit: int = 100) -> list[dict]:
    q = 'SELECT * FROM alerts' + (' WHERE cleared_at IS NULL' if open_only else '') + ' ORDER BY id DESC LIMIT ?'
    return [_alert(r) for r in store.rows(q, (limit,))]


def update_alerts(store: CeoStore, xs: list[dict], now: dt.datetime) -> tuple[list[dict], list[dict]]:
    open_ = {r['indicator']: r for r in store.rows('SELECT * FROM alerts WHERE cleared_at IS NULL')}
    raised, cleared = [], []
    for x in xs:
        cur = open_.get(x['key'])
        level = x['status'] if x['status'] in ('warn', 'critical') else None
        if cur is not None and cur['level'] != level:
            store.execute('UPDATE alerts SET cleared_at = ? WHERE id = ?', (iso(now), cur['id']))
            cleared.append(_alert(store.rows('SELECT * FROM alerts WHERE id = ?', (cur['id'],))[0]))
            cur = None
        if level and cur is None:
            msg = f'{x["label"]}: {x["value_text"]}. {x["detail"]}' + (' Paper income.' if x['paper'] else '')
            c = store.execute('INSERT INTO alerts (ts, level, indicator, message) VALUES (?, ?, ?, ?)',
                              (iso(now), level, x['key'], msg))
            raised.append(_alert(store.rows('SELECT * FROM alerts WHERE id = ?', (c.lastrowid,))[0]))
    return raised, cleared
