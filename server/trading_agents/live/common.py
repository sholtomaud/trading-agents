"""Small helpers shared by the steppers."""
from __future__ import annotations

import datetime as dt

DAY_MS = 86_400_000
CAPITAL = 10000.0


def iso_day(ms) -> str:
    """UTC date of a millisecond time, as velez_gate.iso_day writes it."""
    return dt.datetime.fromtimestamp(int(ms) // 1000, dt.timezone.utc).date().isoformat()


def iso_time(ms) -> str:
    """UTC time to the second with a Z, as velez_gate.to_run writes trade times."""
    return dt.datetime.fromtimestamp(int(ms) // 1000, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def day_ms(day: str) -> int:
    d = dt.date.fromisoformat(day)
    return int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000)


def describe(candidate: dict) -> str:
    """The run description paper.py writes for a directional candidate."""
    return f"Frozen on {candidate['frozen_on']}; every day shown came after that. {candidate['why']}"
