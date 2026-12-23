"""The leaderboards, computed from the newest prices. Pure: no I/O, and `now` is always passed in.

A number is shown only when it was priced: a share, sector or region without a fresh price is left out.
Changes are fractions (0.01 is 1%). A sector's change is the plain average of its shares, so one giant
does not speak for the rest; a crypto sector's is its market value's change.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Any, Iterable

from . import directory as D

ROWS = 10                                   # shown in each gainers or losers list
LIVE_FOR = dt.timedelta(minutes=5)          # Binance only reports a pair when it changes
POLLED_FOR = dt.timedelta(hours=1)          # CoinGecko: when the token last traded
MIN_VOLUME = {'stock': 50_000.0, 'crypto': 1_000_000.0}     # USD in 24 hours, to be ranked
MIN_FUND_VOLUME = 1_000.0                   # and to be listed by name
SPANS = ('7d', '30d', '1y')


def _num(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _time(x: Any) -> dt.datetime | None:
    try:
        t = dt.datetime.fromisoformat(x)
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo is not None else None


@dataclass
class _Polled:
    name: str
    price: float
    change: float
    volume: float
    at: dt.datetime
    refs: dict[str, float]      # span: the price that long ago


@dataclass
class _Live:
    price: float
    change: float
    volume: float
    at: dt.datetime


def _polled(row: Any) -> _Polled | None:
    if not isinstance(row, dict):
        return None
    price, at = _num(row.get('current_price')), _time(row.get('last_updated'))
    day = _num(row.get('price_change_percentage_24h_in_currency'))
    if price is None or price <= 0 or at is None or day is None:
        return None
    refs = {}
    for span in SPANS:
        c = _num(row.get(f'price_change_percentage_{span}_in_currency'))
        if c is not None and c > -100:
            refs[span] = price / (1 + c / 100)
    return _Polled(str(row.get('name') or ''), price, day / 100, _num(row.get('total_volume')) or 0.0, at, refs)


def _mean(xs: Iterable[float | None]) -> float | None:
    xs = list(xs)
    known = [x for x in xs if x is not None]
    return sum(known) / len(known) if known and len(known) * 2 >= len(xs) else None


def fund_row(equity: list[tuple[dt.date, float]]) -> dict[str, Any] | None:
    """The fund's own line, from its daily paper equity; a span longer than its record is unknown."""
    if len(equity) < 2 or equity[-1][1] <= 0:
        return None
    last_day, last = equity[-1]

    def over(days: int) -> float | None:
        ref = [v for d, v in equity if d <= last_day - dt.timedelta(days=days)]
        return last / ref[-1] - 1 if ref and ref[-1] > 0 else None

    return dict(group='Our fund', symbol='FUND', name='Our fund', price=last, live=False, paper=True, as_of=last_day,
                change_24h=over(1), change_7d=over(7), change_30d=over(30), change_1y=over(365))


class Boards:
    def __init__(self) -> None:
        self._polled: dict[tuple[str, str], _Polled] = {}
        self._live: dict[tuple[str, str], _Live] = {}
        self._categories: list[dict[str, Any]] = []

    # -- inputs

    def stocks(self, rows: Any, now: dt.datetime) -> None:
        """Tokenised shares or funds. Several tokens follow one share: the most traded fresh one speaks for it."""
        best: dict[tuple[str, str], _Polled] = {}
        for row in rows if isinstance(rows, list) else []:
            p = _polled(row)
            t = D.underlying(str(row.get('id')), str(row.get('symbol'))) if p else None
            if p is None or t not in D.LISTINGS or now - p.at > POLLED_FOR:
                continue
            have = best.get(('stock', t))
            if have is None or p.volume > have.volume:
                best[('stock', t)] = p
        self._polled.update(best)

    def coins(self, rows: Any, now: dt.datetime) -> None:
        for row in rows if isinstance(rows, list) else []:
            p = _polled(row)
            symbol = str(row.get('symbol')).upper() if p else ''
            if p is None or symbol in D.NOT_RANKED or D.underlying(str(row.get('id')), symbol):
                continue
            have = self._polled.get(('crypto', symbol))
            if have is None or p.at > have.at:      # rows come largest first: a namesake later in one list never wins
                self._polled[('crypto', symbol)] = p

    def categories(self, rows: Any, now: dt.datetime) -> None:
        out = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict) or row.get('id') not in D.CRYPTO_SECTORS:
                continue
            change, at = _num(row.get('market_cap_change_24h')), _time(row.get('updated_at'))
            if change is not None and at is not None:
                out.append(dict(name=D.CRYPTO_SECTORS[row['id']], change_24h=change / 100, at=at))
        if out:
            self._categories = out

    def live(self, ticks: Iterable[tuple[str, float, float, float, dt.datetime]]) -> None:
        """Binance's whole market: (pair, price, price 24 h ago, USD traded, time)."""
        for symbol, close, open_, volume, at in ticks:
            key = D.binance_key(symbol)
            if key is not None:
                self._live[key] = _Live(close, close / open_ - 1, volume, at)

    # -- one symbol

    def quote(self, kind: str, symbol: str, now: dt.datetime) -> dict[str, Any] | None:
        """The newest price and changes: Binance's while it is live, else CoinGecko's; None without a fresh one."""
        live, polled = self._live.get((kind, symbol)), self._polled.get((kind, symbol))
        if live is not None and now - live.at > LIVE_FOR:
            live = None
        if polled is not None and now - polled.at > POLLED_FOR:
            polled = None
        q = live or polled
        if q is None:
            return None
        listing = D.LISTINGS.get(symbol) if kind == 'stock' else None
        name = listing.name if listing else polled.name if polled else symbol
        refs = polled.refs if polled is not None else {}
        return dict(symbol=symbol, name=name, kind=listing.kind if listing else 'crypto',
                    sector=listing.sector if listing else None, price=q.price, change_24h=q.change, volume=q.volume,
                    live=live is not None, **{f'change_{s}': q.price / refs[s] - 1 if s in refs else None for s in SPANS})

    def _quotes(self, kind: str, now: dt.datetime) -> list[dict[str, Any]]:
        """Every symbol of a kind traded enough to rank, without geared funds."""
        symbols = {s for k, s in (*self._live, *self._polled) if k == kind}
        out = [q for q in (self.quote(kind, s, now) for s in sorted(symbols)) if q is not None]
        return [q for q in out if q['volume'] >= MIN_VOLUME[kind] and q['kind'] != 'leveraged']

    # -- the boards

    def movers(self, now: dt.datetime) -> dict[str, dict[str, list[dict[str, Any]]]]:
        out = {}
        for key, kind in (('stocks', 'stock'), ('crypto', 'crypto')):
            qs = self._quotes(kind, now)
            up = sorted((q for q in qs if q['change_24h'] > 0), key=lambda q: -q['change_24h'])
            down = sorted((q for q in qs if q['change_24h'] < 0), key=lambda q: q['change_24h'])
            out[key] = dict(gainers=up[:ROWS], losers=down[:ROWS])
        return out

    def sectors(self, now: dt.datetime) -> dict[str, list[dict[str, Any]]]:
        by: dict[str, list[dict[str, Any]]] = {}
        for q in self._quotes('stock', now):
            if q['kind'] == 'stock':
                by.setdefault(q['sector'], []).append(q)
        stocks = []
        for name, qs in by.items():
            qs.sort(key=lambda q: -q['change_24h'])
            stocks.append(dict(name=name, change_24h=_mean(q['change_24h'] for q in qs), change_30d=_mean(q['change_30d'] for q in qs),
                               up=sum(q['change_24h'] > 0 for q in qs), count=len(qs), best=qs[0]['symbol'], worst=qs[-1]['symbol']))
        crypto = [dict(name=c['name'], change_24h=c['change_24h'], change_30d=None, up=None, count=None, best=None, worst=None)
                  for c in self._categories if now - c['at'] <= POLLED_FOR]
        return {k: sorted(v, key=lambda s: -s['change_24h']) for k, v in (('stocks', stocks), ('crypto', crypto))}

    def regions(self, now: dt.datetime) -> list[dict[str, Any]]:
        out = []
        for name, funds in D.REGIONS:
            q = next((q for q in (self._listed(f, now) for f in funds) if q is not None), None)
            if q is not None:
                out.append(dict(name=name, fund=q['symbol'], change_24h=q['change_24h'], change_30d=q['change_30d']))
        return sorted(out, key=lambda r: -r['change_24h'])

    def _listed(self, symbol: str, now: dt.datetime) -> dict[str, Any] | None:
        q = self.quote('stock', symbol, now)
        return q if q is not None and q['volume'] >= MIN_FUND_VOLUME else None

    def funds(self, now: dt.datetime, ours: dict[str, Any] | None) -> list[dict[str, Any]]:
        """Our fund, then index funds, sector funds, bonds and commodities, and blue chips, against the S&P 500."""
        sp = self._listed('SPY', now)
        rows = [ours] if ours is not None else []
        for group, symbols in D.FUND_GROUPS:
            qs = [q for q in (self._listed(s, now) for s in symbols) if q is not None]
            qs.sort(key=lambda q: -(q['change_30d'] if q['change_30d'] is not None else -math.inf))
            rows += [dict({k: q[k] for k in ('symbol', 'name', 'price', 'live', 'change_24h', 'change_7d', 'change_30d', 'change_1y')},
                          group=group, paper=False, as_of=None) for q in qs]
        base = sp['change_30d'] if sp is not None else None
        return [dict(r, vs_sp500_30d=None if base is None or r['change_30d'] is None else r['change_30d'] - base) for r in rows]

    def pulse(self, now: dt.datetime) -> list[dict[str, Any]]:
        """The market in a few numbers: how many shares and coins are up, and what the usual gauges did."""
        out = []
        for key, name, kind in (('stocks_up', 'Shares rising', 'stock'), ('crypto_up', 'Coins rising', 'crypto')):
            qs = [q for q in self._quotes(kind, now) if q['kind'] != 'etf']
            if qs:
                out.append(dict(key=key, name=name, change_24h=_mean(q['change_24h'] for q in qs),
                                up=sum(q['change_24h'] > 0 for q in qs), count=len(qs)))
        gauges = [('SPY', 'S&P 500', 'stock'), ('QQQ', 'Nasdaq 100', 'stock'), ('BTC', 'Bitcoin', 'crypto'), ('GLD', 'Gold', 'stock'),
                  ('USO', 'Oil', 'stock'), ('TLT', 'Long US Treasuries', 'stock')]
        for symbol, name, kind in gauges:
            q = self._listed(symbol, now) if kind == 'stock' else self.quote(kind, symbol, now)
            if q is not None:
                out.append(dict(key=symbol, name=name, change_24h=q['change_24h'], up=None, count=None))
        return out
