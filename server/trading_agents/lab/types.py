"""Types shared by the lab's data cache, job pool, method plug-ins and rooms.

Kept small and stable: the data cache produces `Bars`, methods consume them, the job pool runs
`Job`s whose payloads name a method and its parameters, and every evaluation becomes a `Trial`.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

import numpy as np

# Columns of a bar array, as fixtures/market and the vendored engines use them.
BAR_COLUMNS = ('t_ms', 'open', 'high', 'low', 'close', 'volume', 'taker_buy_volume')


@dataclass(frozen=True)
class Bars:
    """Klines for one symbol: an (n, 7) float array in BAR_COLUMNS order, oldest first."""
    symbol: str            # e.g. 'BTCUSDT'
    interval: str          # '1m' to '1d' (lab/data.py INTERVAL_MS)
    market: str            # 'spot' or 'perp'
    data: np.ndarray


@dataclass(frozen=True)
class Funding:
    """Perpetual funding prints for one symbol: an (n, 2) array of (t_ms, rate)."""
    symbol: str
    data: np.ndarray


@dataclass(frozen=True)
class Window:
    """A half-open date range [start, end) used for train, validation or test."""
    kind: str              # 'train' | 'validation' | 'test' | 'forward'
    start: dt.date
    end: dt.date


@dataclass(frozen=True)
class Costs:
    """Trading costs every evaluation charges (AGENTS.md: costs are not optional)."""
    fee: float = 0.001         # per side, fraction of notional
    slippage: float = 0.0002   # per side, fraction of price
    funding: bool = True       # charge or credit perp funding where a method holds perps
    scale: float = 1.0         # cost multiplier for robustness checks (2.0 = doubled costs); never below 1 for evidence


@dataclass
class Trial:
    """One evaluated configuration: what the trial ledger stores for every run, pass or fail."""
    agent_id: str
    room_id: str
    family: str
    params: dict[str, Any]
    symbols: tuple[str, ...]
    window: Window
    metrics: dict[str, float]          # sharpe, total_return, max_dd, trades, win_rate, fees, buy_and_hold_return ...
    behaviour: tuple[float, ...]       # descriptor for the diversity archive
    code_hash: str                     # hash of the method's source, so a frozen graduate is reproducible
    created_at: dt.datetime
    id: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)
