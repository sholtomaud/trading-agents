"""Directives: the CEO's typed input to every agent (docs/ceo-plan.md, work package 20).

A directive has a type from a fixed list, a scope (the fund, a floor, a trader, a strategy or a lab
room), parameters checked per type, the CEO's own words as the reason, and an optional expiry.
Directives are stored as issued and never edited: revoking one writes a separate revocation row.

When a directive is in force
    A decision at the close of fund day d (the daily mark, 00:00 UTC of d + 1) obeys a directive
    issued before that moment and not revoked or expired by it. Decisions already taken at earlier
    closes are never revisited, so a directive issued today changes no past day's result.

Who enforces what (`Policy` is what fund.py and the lab read; pure, no I/O)
    symbol_ban, family_ban   traders skip the strategies at their next close; the lab stops spawning
                             and scheduling agents of a banned family (family_ban, fund/floor/room scope)
    max_drawdown             tightens the strategies' probation limit ([risk] max_trial_drawdown) from
                             its next close, and the floor risk manager's drawdown limits
    max_gross_leverage       tightens the floor risk manager's gross leverage limit
    solvency                 the fund's NAV after costs must keep `reserve_months` of operating costs;
                             at each close a floor may put at risk only its share of NAV above its share
                             of the reserve, and only in strategies that made money over the last 30
                             days (cash generators); the rest is held in cash, with the reason recorded
    long_hold                a holding in a loss is cut at the close when the posterior chance of it
                             being above its cost by `horizon_days` after its forward start (the runway's
                             sceptical prior, ceo/runway.py) is below `min_p_gain`
    cost_budget              metered token and compute spend over 30 days against `monthly_usd`; a
                             breach is raised when it is over (`within_budget` for callers)
    note                     not enforced: shown to people and to the assistant
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

from ..config import known_families
from .store import CeoStore, iso, parse_ts

UTC = dt.timezone.utc
FLOORS = ('directional', 'market_neutral')
FLOOR_NAMES = {'directional': 'Directional', 'market_neutral': 'Market-neutral'}
SCOPES = {
    'solvency': ('fund',), 'cost_budget': ('fund',), 'long_hold': ('fund', 'floor', 'strategy'),
    'max_gross_leverage': ('fund', 'floor', 'trader'), 'max_drawdown': ('fund', 'floor', 'strategy'),
    'symbol_ban': ('fund', 'floor', 'trader'), 'family_ban': ('fund', 'floor', 'trader', 'room'),
    'note': ('fund', 'floor', 'trader', 'strategy', 'room'),
}
PARAMS = {
    'solvency': {'reserve_months'}, 'long_hold': {'min_p_gain', 'horizon_days'}, 'max_gross_leverage': {'limit'},
    'max_drawdown': {'limit'}, 'symbol_ban': {'symbols'}, 'family_ban': {'families'}, 'cost_budget': {'monthly_usd'},
    'note': {'text'},
}
_SYMBOL = re.compile(r'^[A-Z0-9]{2,30}$')
_ID = re.compile(r'^[A-Za-z0-9_.:\-]{1,80}$')
BREACHES_SHOWN = 100


def _num(params: dict, key: str, lo: float, hi: float, lo_open: bool = False, hi_open: bool = False) -> float:
    v = params.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        raise ValueError(f'{key}: expected a number')
    v = float(v)
    if (v <= lo if lo_open else v < lo) or (v >= hi if hi_open else v > hi):
        raise ValueError(f'{key} = {v:g}: expected {"more than" if lo_open else "at least"} {lo:g} and '
                         f'{"less than" if hi_open else "at most"} {hi:g}')
    return v


def validate(d: Any, now: dt.datetime) -> dict:
    """Check a DirectiveIn; return its normalised parameters. Raises ValueError with the reason."""
    t, kind, sid = d.type, d.scope_kind, d.scope_id
    if t not in SCOPES:
        raise ValueError(f'unknown directive type {t!r}')
    if not (d.reason or '').strip():
        raise ValueError('reason: give the reason in your own words')
    if kind not in SCOPES[t]:
        raise ValueError(f'a {t} directive applies to {" or ".join(SCOPES[t])} scope, not {kind}')
    if kind == 'fund':
        if sid:
            raise ValueError('fund scope takes no scope_id')
    else:
        if not sid or not _ID.match(sid):
            raise ValueError(f'{kind} scope needs a scope_id')
        if kind == 'floor' and sid not in FLOORS:
            raise ValueError(f'scope_id {sid!r}: floors are {", ".join(FLOORS)}')
    if d.expires_at is not None and d.expires_at <= now:
        raise ValueError('expires_at is in the past')
    p = dict(d.params or {})
    extra = set(p) - PARAMS[t]
    if extra:
        raise ValueError(f'unknown parameter(s) for {t}: {", ".join(sorted(extra))}')
    missing = PARAMS[t] - set(p)
    if missing:
        raise ValueError(f'missing parameter(s) for {t}: {", ".join(sorted(missing))}')
    if t == 'solvency':
        return {'reserve_months': _num(p, 'reserve_months', 0, 60, lo_open=True)}
    if t == 'long_hold':
        h = _num(p, 'horizon_days', 1, 3650 * 3)
        if h != int(h):
            raise ValueError('horizon_days: expected a whole number of days')
        return {'min_p_gain': _num(p, 'min_p_gain', 0, 1, lo_open=True, hi_open=True), 'horizon_days': int(h)}
    if t == 'max_gross_leverage':
        return {'limit': _num(p, 'limit', 0, 100, lo_open=True)}
    if t == 'max_drawdown':
        return {'limit': _num(p, 'limit', 0, 1, lo_open=True, hi_open=True)}
    if t == 'symbol_ban':
        xs = p['symbols']
        if not isinstance(xs, list) or not xs or not all(isinstance(x, str) for x in xs):
            raise ValueError('symbols: expected a non-empty list such as ["DOGEUSDT"]')
        xs = sorted({x.strip().upper() for x in xs})
        for x in xs:
            if not _SYMBOL.match(x):
                raise ValueError(f'symbols: {x!r} is not a symbol such as BTCUSDT')
        return {'symbols': xs}
    if t == 'family_ban':
        xs = p['families']
        if not isinstance(xs, list) or not xs or not all(isinstance(x, str) for x in xs):
            raise ValueError('families: expected a non-empty list such as ["breakout"]')
        xs = sorted({x.strip() for x in xs})
        for x in xs:
            if x not in known_families():
                raise ValueError(f'families: unknown family {x!r}; known: {", ".join(known_families())}')
        return {'families': xs}
    if t == 'cost_budget':
        return {'monthly_usd': _num(p, 'monthly_usd', 0, 1e9)}
    text = p['text'].strip() if isinstance(p['text'], str) else ''
    if not text:
        raise ValueError('a note needs its text')
    return {'text': text}


def _scope_text(kind: str, sid: str | None) -> str:
    if kind == 'fund':
        return 'the whole fund'
    if kind == 'floor':
        return f'the {FLOOR_NAMES.get(sid, sid)} floor'
    return f'{kind} {sid}'


def summary(t: str, kind: str, sid: str | None, p: dict) -> str:
    where = _scope_text(kind, sid)
    if t == 'solvency':
        return (f'The fund must keep NAV, after every cost, above {p["reserve_months"]:g} months of operating costs. '
                'Below it, floors put at risk only what is above the reserve, in strategies that made money over '
                'the last 30 days; the rest is held in cash.')
    if t == 'long_hold':
        return (f'In {where}, a holding in a loss is cut at the next close unless the chance it is above its cost '
                f'{p["horizon_days"]} days after it started is at least {p["min_p_gain"]:.0%}.')
    if t == 'max_gross_leverage':
        return f'Gross leverage in {where} must stay at or under {p["limit"]:g}x (the risk manager\'s limit).'
    if t == 'max_drawdown':
        return (f'Drawdown limit of {p["limit"]:.0%} in {where}: strategies past it go on probation and the risk '
                'manager flags it.')
    if t == 'symbol_ban':
        return f'Traders in {where} hold no strategy that trades {", ".join(p["symbols"])}.'
    if t == 'family_ban':
        return (f'No {", ".join(p["families"])} strategies in {where}: traders drop them and the lab stops '
                'spawning them.')
    if t == 'cost_budget':
        return f'Token and compute spend capped at ${p["monthly_usd"]:,.0f} a month; over it is a breach.'
    text = p.get('text')
    note = f'Note to {where}: \u201c{text}\u201d. ' if text else ''
    return note + 'Not enforced: shown to people and to the assistant.'


# ------------------------------------------------------------------------------- the store

def _row(r, now: dt.datetime) -> dict:
    p = json.loads(r['params'])
    revoked = parse_ts(r['revoked_at'])
    expires = parse_ts(r['expires_at'])
    active = revoked is None and (expires is None or expires > now)
    return dict(id=r['id'], type=r['type'], scope_kind=r['scope_kind'], scope_id=r['scope_id'], params=p,
                reason=r['reason'], expires_at=expires, issued_at=parse_ts(r['issued_at']), revoked_at=revoked,
                active=active, enforced=r['type'] != 'note',
                summary=summary(r['type'], r['scope_kind'], r['scope_id'], p))


_SELECT = ('SELECT d.*, v.revoked_at FROM directives d LEFT JOIN revocations v ON v.directive_id = d.id')


def listing(store: CeoStore, now: dt.datetime) -> list[dict]:
    return [_row(r, now) for r in store.rows(_SELECT + ' ORDER BY d.id DESC')]


def get(store: CeoStore, did: int, now: dt.datetime) -> dict | None:
    r = store.rows(_SELECT + ' WHERE d.id = ?', (did,))
    return _row(r[0], now) if r else None


def issue(store: CeoStore, d: Any, now: dt.datetime) -> dict:
    p = validate(d, now)
    cur = store.execute('INSERT INTO directives (type, scope_kind, scope_id, params, reason, issued_at, expires_at)'
                        ' VALUES (?, ?, ?, ?, ?, ?, ?)',
                        (d.type, d.scope_kind, d.scope_id, json.dumps(p), d.reason.strip(), iso(now),
                         iso(d.expires_at)), bump=True)
    return get(store, cur.lastrowid, now)


def revoke(store: CeoStore, did: int, now: dt.datetime) -> dict | None:
    if get(store, did, now) is None:
        return None
    store.execute('INSERT OR IGNORE INTO revocations (directive_id, revoked_at) VALUES (?, ?)', (did, iso(now)),
                  bump=True)
    return get(store, did, now)


# ------------------------------------------------------------------------------- breaches

def _breach(r) -> dict:
    return dict(id=r['id'], directive_id=r['directive_id'], ts=parse_ts(r['ts']), message=r['message'],
                cleared_at=parse_ts(r['cleared_at']))


def breaches(store: CeoStore, limit: int = BREACHES_SHOWN) -> list[dict]:
    return [_breach(r) for r in store.rows('SELECT * FROM breaches ORDER BY id DESC LIMIT ?', (limit,))]


def open_breaches(store: CeoStore) -> list[dict]:
    return [_breach(r) for r in store.rows('SELECT * FROM breaches WHERE cleared_at IS NULL ORDER BY id DESC')]


def update_breaches(store: CeoStore, current: dict[tuple[int, str], str],
                    now: dt.datetime) -> tuple[list[dict], list[dict]]:
    """`current` maps (directive id, key) to a message for every breach that holds now. Raises a breach
    for each new one and clears those that no longer hold. Returns (raised, cleared)."""
    open_ = {(r['directive_id'], r['key']): r for r in
             store.rows('SELECT * FROM breaches WHERE cleared_at IS NULL')}
    raised, cleared = [], []
    for k, msg in current.items():
        if k not in open_:
            cur = store.execute('INSERT INTO breaches (directive_id, key, ts, message) VALUES (?, ?, ?, ?)',
                                (k[0], k[1], iso(now), msg))
            raised.append(_breach(store.rows('SELECT * FROM breaches WHERE id = ?', (cur.lastrowid,))[0]))
    for k, r in open_.items():
        if k not in current:
            store.execute('UPDATE breaches SET cleared_at = ? WHERE id = ?', (iso(now), r['id']))
            cleared.append(_breach(store.rows('SELECT * FROM breaches WHERE id = ?', (r['id'],))[0]))
    return raised, cleared


# ------------------------------------------------------------------------------- the policy

def close_of(d: dt.date) -> dt.datetime:
    """The moment fund day d's close is decided: 00:00 UTC of the next day."""
    return dt.datetime.combine(d + dt.timedelta(days=1), dt.time(), UTC)


@dataclass
class Policy:
    """What the book (fund.py), the floor risk manager and the lab read: the directives with their
    times, and the fixed daily costs the solvency rule charges. Pure: no I/O."""
    directives: list[dict] = field(default_factory=list)
    fixed_daily: float = 0.0          # [costs] hosting + salary + compute + other, per day
    monthly_costs: float = 0.0        # operating costs per month, for the solvency reserve
    prior_days: float = 30.0          # the runway's sceptical prior, for long_hold
    prior_vol_annual: float = 0.6
    prior_edge_annual: float = 0.5
    # What the settings forms saved (settings_form.py): [(first UTC day, {name: value})], oldest first and
    # starting with the .ini's values at date.min. Empty: nothing was saved, and the values above hold throughout.
    steps: list[tuple[dt.date, dict[str, float]]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.key = (json.dumps([(d['id'], d['type'], d['scope_kind'], d['scope_id'], d['params'], iso(d['issued_at']),
                                 iso(d.get('revoked_at')), iso(d.get('expires_at'))) for d in self.directives],
                               sort_keys=True), self.fixed_daily, self.monthly_costs,
                    self.prior_days, self.prior_vol_annual, self.prior_edge_annual,
                    tuple((d, tuple(sorted(v.items()))) for d, v in self.steps))

    def __bool__(self) -> bool:
        return bool(self.directives or self.steps)

    def in_force_at(self, t: str, at: dt.datetime) -> list[dict]:
        return [d for d in self.directives if d['type'] == t and d['issued_at'] <= at
                and (d.get('revoked_at') is None or d['revoked_at'] > at)
                and (d.get('expires_at') is None or d['expires_at'] > at)]

    def in_force(self, t: str, d: dt.date) -> list[dict]:
        return self.in_force_at(t, close_of(d))

    @staticmethod
    def applies(x: dict, floor: str | None, trader: str | None = None, sid: str | None = None,
                room: str | None = None) -> bool:
        k, i = x['scope_kind'], x['scope_id']
        return (k == 'fund' or (k == 'floor' and i == floor) or (k == 'trader' and i == trader)
                or (k == 'strategy' and i == sid) or (k == 'room' and i == room))

    def barred(self, family: str, symbols, floor: str, trader: str | None, sid: str | None,
               d: dt.date) -> str | None:
        """Why traders may not hold this strategy at the close of day d, or None."""
        for x in self.in_force('family_ban', d):
            if self.applies(x, floor, trader, sid) and family in x['params']['families']:
                return f'directive {x["id"]} bans the {family} family'
        syms = set(symbols or ())
        for x in self.in_force('symbol_ban', d):
            hit = syms & set(x['params']['symbols'])
            if self.applies(x, floor, trader, sid) and hit:
                return f'directive {x["id"]} bans {", ".join(sorted(hit))}'
        return None

    def lab_barred(self, room: str, floor: str | None, family: str, at: dt.datetime) -> bool:
        return any(self.applies(x, floor, None, None, room) and x['scope_kind'] != 'trader'
                   and family in x['params']['families'] for x in self.in_force_at('family_ban', at))

    def drawdown_limit(self, floor: str, sid: str | None, d: dt.date, default: float) -> float:
        lims = [x['params']['limit'] for x in self.in_force('max_drawdown', d) if self.applies(x, floor, None, sid)]
        return min([default] + lims)

    def leverage_limit(self, floor: str | None, at: dt.datetime, default: float) -> float:
        lims = [x['params']['limit'] for x in self.in_force_at('max_gross_leverage', at)
                if x['scope_kind'] == 'fund' or self.applies(x, floor)]
        return min([default] + lims)

    def reserve_months(self, d: dt.date) -> float | None:
        xs = self.in_force('solvency', d)
        return max(x['params']['reserve_months'] for x in xs) if xs else None

    def costs_through(self, start: dt.date, d: dt.date) -> float:
        """Fixed costs charged from the fund's first day to day d: one day's worth per day after the first."""
        if not self.steps:
            return self.fixed_daily * max(0, (d - start).days)
        total, first, last = 0.0, start.toordinal() + 1, d.toordinal()
        for i, (day, v) in enumerate(self.steps):
            end = self.steps[i + 1][0].toordinal() - 1 if i + 1 < len(self.steps) else last
            total += v['fixed_daily'] * max(0, min(end, last) - max(day.toordinal(), first) + 1)
        return total

    def monthly_at(self, d: dt.date) -> float:
        """Operating costs per month as they stood on day d."""
        return self.setting('monthly_costs', d, self.monthly_costs)

    def setting(self, name: str, d: dt.date, default: float) -> float:
        """A setting as it stood on day d, or `default` when no settings form was ever saved."""
        return next((v[name] for day, v in reversed(self.steps) if day <= d), default)

    def long_holds(self, floor: str, sid: str, d: dt.date) -> list[dict]:
        return [x for x in self.in_force('long_hold', d) if self.applies(x, floor, None, sid)]
