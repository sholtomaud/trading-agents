"""Market data for the lab tests: the recorded fixtures as `Bars`/`Funding`, and synthetic plumbing data.

Synthetic series exercise mechanics only; nothing computed on them is a return (AGENTS.md).
"""
import datetime as dt
import functools
import json
import os

import numpy as np

from trading_agents.config import REPO_ROOT
from trading_agents.lab.methods.base import MarketData
from trading_agents.lab.types import Bars, Funding

MARKET = os.path.join(REPO_ROOT, 'fixtures', 'market')
GOLDEN = os.path.join(REPO_ROOT, 'fixtures', 'golden')
VENDOR = os.path.join(REPO_ROOT, 'vendor', 'velez_research')
DAY_MS = 86_400_000
HOUR_MS = 3_600_000


def golden(name):
    with open(os.path.join(GOLDEN, f'forward_{name}.json'), encoding='utf-8') as f:
        return json.load(f)


def candidate(name):
    for d in ('realdata', 'carry'):
        p = os.path.join(VENDOR, d, 'candidates', f'{name}.json')
        if os.path.exists(p):
            with open(p, encoding='utf-8') as f:
                return json.load(f)
    raise KeyError(name)


def cutoff():
    with open(os.path.join(MARKET, 'manifest.json'), encoding='utf-8') as f:
        return dt.date.fromisoformat(json.load(f)['cutoff'])


def resample(a, k):
    """k consecutive 5m bars into one (as velez_gate.resample does)."""
    from trading_agents.lab.vendored import velez_gate
    return velez_gate().resample(a, k)


@functools.lru_cache(maxsize=None)
def recorded():
    """Recorded BTC and ETH spot bars (1h and 1d) and BTC perp funding prints."""
    z = np.load(os.path.join(MARKET, 'velez_5m.npz'))
    bars = []
    for key, sym in (('btc', 'BTCUSDT'), ('eth', 'ETHUSDT')):
        bars.append(Bars(sym, '1h', 'spot', resample(z[key], 12)))
        bars.append(Bars(sym, '1d', 'spot', resample(z[key], 288)))
    return MarketData(bars, [Funding('BTCUSDT', z['funding'])])


@functools.lru_cache(maxsize=None)
def recorded_carry():
    """carry_series.json as daily spot and perp bars per coin, and one funding print per day holding that day's sum."""
    with open(os.path.join(MARKET, 'carry_series.json'), encoding='utf-8') as f:
        series = json.load(f)['series']
    bars, funding = [], []
    for coin, s in series.items():
        sym = coin + 'USDT'
        for market in ('spot', 'perp'):
            rows = []
            for day, close in sorted(s[market].items()):
                t = _day_ms(day)
                c = np.nan if close is None else float(close)
                rows.append((t, c, c, c, c, 0.0, 0.0))
            bars.append(Bars(sym, '1d', market, np.array(rows)))
        funding.append(Funding(sym, np.array([(_day_ms(d) + 1, v[0]) for d, v in sorted(s['fund'].items())])))
    return MarketData(bars, funding)


def _day_ms(day):
    d = dt.date.fromisoformat(day)
    return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000)


START = dt.date(2024, 1, 1)


def synthetic_bars(symbol='BTCUSDT', days=120, seed=0, interval_ms=HOUR_MS, market='perp', interval='1h', vol=0.004):
    """A random-walk market for mechanics tests (not evidence of anything)."""
    rng = np.random.default_rng(seed)
    n = days * DAY_MS // interval_ms
    t = _day_ms(START.isoformat()) + np.arange(n) * interval_ms
    c = 20000 * np.exp(np.cumsum(rng.normal(0, vol, n)))
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) * 1.002
    l = np.minimum(o, c) * 0.998
    v = rng.uniform(10, 20, n)
    tb = v * rng.uniform(0.3, 0.7, n)
    return Bars(symbol, interval, market, np.column_stack([t, o, h, l, c, v, tb]).astype(float))


def synthetic_funding(symbol='BTCUSDT', days=120, seed=0, rate=None):
    rng = np.random.default_rng(seed + 1000)
    t = _day_ms(START.isoformat()) + np.arange(days * 3) * 8 * HOUR_MS
    r = np.full(len(t), rate) if rate is not None else rng.normal(1e-4, 1e-4, len(t))
    return Funding(symbol, np.column_stack([t, r]).astype(float))


def synthetic_market(symbols=('BTCUSDT', 'ETHUSDT'), days=120, seed=0):
    """1h spot and perp bars, 1d spot and perp bars, and funding, for every symbol."""
    bars, funding = [], []
    for k, sym in enumerate(symbols):
        for market in ('spot', 'perp'):
            h = synthetic_bars(sym, days, seed + k, market=market)
            bars.append(h)
            bars.append(Bars(sym, '1d', market, resample(h.data, 288)))
        funding.append(synthetic_funding(sym, days, seed + k))
    return MarketData(bars, funding)
