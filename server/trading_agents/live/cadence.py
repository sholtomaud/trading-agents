"""When a strategy decides: at the close of its own bars, whatever their size (docs/schema-v0.md, "The desk").

Intervals are Binance's: 1s to 1M. Fixed ones count from the epoch; weeks open on Monday and months on
the 1st, both 00:00 UTC. A boundary belongs to the bar that just closed.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

SECOND_MS = 1000
WEEK_MS = 7 * 86_400_000
MONDAY_MS = 4 * 86_400_000          # 1970-01-05, the first Monday after the epoch
UNIT_MS = {'s': SECOND_MS, 'm': 60_000, 'h': 3_600_000, 'd': 86_400_000}
UNIT_WORDS = {'s': 'second', 'm': 'minute', 'h': 'hour', 'd': 'day', 'w': 'week', 'M': 'month'}
INTERVALS = ('1s', '1m', '3m', '5m', '15m', '30m', '1h', '2h', '4h', '6h', '8h', '12h', '1d', '3d', '1w', '1M')


def _check(interval: str) -> None:
    if interval not in INTERVALS:
        raise ValueError(f'interval {interval!r}: expected one of {", ".join(INTERVALS)}')


def _month(ms: int, add: int = 0) -> int:
    d = dt.datetime.fromtimestamp(ms // 1000, dt.timezone.utc)
    n = d.year * 12 + d.month - 1 + add
    return int(dt.datetime(n // 12, n % 12 + 1, 1, tzinfo=dt.timezone.utc).timestamp() * 1000)


def length_ms(interval: str) -> int:
    """How long one bar lasts (31 days for a month): for ordering and waiting, not for finding closes."""
    _check(interval)
    if interval == '1w':
        return WEEK_MS
    if interval == '1M':
        return 31 * UNIT_MS['d']
    return int(interval[:-1]) * UNIT_MS[interval[-1]]


def last_close(ms: float, interval: str) -> int:
    """The newest bar close at or before `ms`."""
    _check(interval)
    ms = int(ms)
    if interval == '1M':
        return _month(ms)
    origin = MONDAY_MS if interval == '1w' else 0
    step = length_ms(interval)
    return (ms - origin) // step * step + origin


def next_close(ms: float, interval: str) -> int:
    """The first bar close after `ms`."""
    last = last_close(ms, interval)
    return _month(last, 1) if interval == '1M' else last + length_ms(interval)


def interval_of(params: dict[str, Any], needs: Any) -> str:
    """How often a strategy decides: its own `interval`, else the smallest bar it reads."""
    own = params.get('interval')
    if own is not None:
        _check(own)
        return own
    if not needs.bars:
        raise ValueError('a strategy that reads no bars has no cadence')
    return min((b[1] for b in needs.bars), key=length_ms)


def words(interval: str) -> str:
    """'every hour', 'every 4 hours'."""
    _check(interval)
    n, unit = int(interval[:-1]), UNIT_WORDS[interval[-1]]
    return f'every {unit}' if n == 1 else f'every {n} {unit}s'
