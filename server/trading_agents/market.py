"""Market data for the engines: the recorded fixtures, or the public Binance archive.

A market answers two questions: which is the newest complete UTC day (`latest_day`), and what
are the engines' inputs up to and including a given day (`load`). The inputs are a
`MarketData`: the arrays `paper.py fetch` saves (5m spot bars for BTC and ETH, BTC perp
funding prints) and, per carry coin, the daily closes and funding `paper_carry` reads, in the
same form as fixtures/market/carry_series.json.

`ArchiveMarket` downloads through the vendored code paths (`paper.py fetch`, and
`paper_carry`'s daily closes and funding). Everything that touches the network is injectable,
so tests never do. A download that fails or comes back short raises `MarketError`.
"""
from __future__ import annotations

import datetime as dt
import functools
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

import numpy as np

from . import trials as T
from .config import REPO_ROOT
from .stream import utcnow

BASE_URL = 'https://data.binance.vision/data'
DAY_MS = 86_400_000
BAR_MS = 300_000
FIXTURES = os.path.join(REPO_ROOT, 'fixtures', 'market')
PAPER = os.path.join(T.VENDOR, 'realdata', 'paper.py')
CARRY_DIR = os.path.join(T.VENDOR, 'carry')
ARRAY_FILES = {'btc': 'btcusdt_5m.npy', 'eth': 'ethusdt_5m.npy', 'funding': 'btcusdt_funding.npy'}

# {coin: {'spot': {iso day: close}, 'perp': {iso day: close}, 'fund': {iso day: [sum, estimated]}}}
CarrySeries = dict[str, dict[str, dict[str, Any]]]


class MarketError(Exception):
    """The archive could not be reached, or did not have the requested day yet."""


def day_end_ms(day: dt.date) -> int:
    """Milliseconds at the end of `day` (midnight UTC after it)."""
    return int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc).timestamp() * 1000) + DAY_MS


@functools.cache
def carry_module():
    """The vendored paper_carry module (imported once; it lives outside the package)."""
    if CARRY_DIR not in sys.path:
        sys.path.insert(0, CARRY_DIR)
    return importlib.import_module('paper_carry')


def carry_coins(globs: tuple[str, ...] = T.CANDIDATE_GLOBS) -> dict[str, dt.date]:
    """{coin: earliest carry trial start using it}."""
    out: dict[str, dt.date] = {}
    for cand in T.load_candidates(globs).values():
        if cand['engine'] != 'carry':
            continue
        start = dt.date.fromisoformat(cand['trial_start'])
        for coin in cand['coins']:
            out[coin] = min(out.get(coin, start), start)
    return out


@dataclass
class MarketData:
    day: dt.date
    arrays: dict[str, np.ndarray]
    carry: CarrySeries = field(default_factory=dict)

    def write_npy(self, directory: str) -> None:
        """Save the arrays where `paper.py` (VELEZ_PAPER_DATA) expects them."""
        os.makedirs(directory, exist_ok=True)
        for key, name in ARRAY_FILES.items():
            np.save(os.path.join(directory, name), self.arrays[key])


class Market(Protocol):
    def latest_day(self) -> dt.date | None: ...
    def load(self, day: dt.date) -> MarketData: ...


def _truncate(arrays: dict[str, np.ndarray], day: dt.date) -> dict[str, np.ndarray]:
    end = day_end_ms(day)
    return {k: a[a[:, 0] < end] for k, a in arrays.items()}


def _carry_through(series: CarrySeries, day: dt.date) -> CarrySeries:
    last = day.isoformat()
    return {coin: {k: {d: v for d, v in s[k].items() if d <= last} for k in s} for coin, s in series.items()}


class FixtureMarket:
    """fixtures/market, optionally pretending the archive ends at `cutoff` (for tests and offline runs)."""

    def __init__(self, directory: str = FIXTURES, cutoff: dt.date | None = None):
        self.directory = directory
        self.cutoff = cutoff

    @functools.cached_property
    def _recorded(self) -> tuple[dt.date, dict[str, np.ndarray], CarrySeries]:
        with open(os.path.join(self.directory, 'manifest.json'), encoding='utf-8') as f:
            recorded = dt.date.fromisoformat(json.load(f)['cutoff'])
        with np.load(os.path.join(self.directory, 'velez_5m.npz')) as z:
            arrays = {k: z[k] for k in ARRAY_FILES}
        with open(os.path.join(self.directory, 'carry_series.json'), encoding='utf-8') as f:
            series = json.load(f)['series']
        return recorded, arrays, series

    def latest_day(self) -> dt.date | None:
        recorded = self._recorded[0]
        return min(recorded, self.cutoff) if self.cutoff else recorded

    def load(self, day: dt.date) -> MarketData:
        latest = self.latest_day()
        if latest is None or day > latest:
            raise MarketError(f'fixtures end on {latest}, no data for {day}')
        _, arrays, series = self._recorded
        return MarketData(day, _truncate(arrays, day), _carry_through(series, day))


# -- the Binance archive -----------------------------------------------------------------------

Runner = Callable[[list[str], dict[str, str]], Any]
CarryFetcher = Callable[[str, dt.date, dt.date], dict[str, dict[str, Any]]]
Exists = Callable[[str], bool]


def run_subprocess(argv: list[str], env: dict[str, str]) -> None:
    subprocess.run(argv, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                   timeout=3600)


def url_exists(url: str, timeout: float = 30.0) -> bool:
    """HEAD the URL: True if published, False on 404; anything else raises."""
    req = urllib.request.Request(url, method='HEAD')
    try:
        with urllib.request.urlopen(req, timeout=timeout):
            return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def archive_carry_series(coin: str, first: dt.date, last: dt.date) -> dict[str, dict[str, Any]]:
    """Daily spot and perp closes for first..last and funding for the days after `first`, as
    fixtures/market/carry_series.json stores them (the same calls `tools/fixtures.py record` makes)."""
    PC = carry_module()
    sym = coin + 'USDT'
    days = [first + dt.timedelta(days=i) for i in range(1, (last - first).days + 1)]
    fund = PC.daily_funding(sym, days)
    s: dict[str, dict[str, Any]] = {'spot': {}, 'perp': {}, 'fund': {d.isoformat(): [v, est] for d, (v, est) in fund.items()}}
    for d in [first] + days:
        s['spot'][d.isoformat()] = PC._daily_close('spot', sym, d)
        s['perp'][d.isoformat()] = PC._daily_close('perp', sym, d)
    return s


class ArchiveMarket:
    """data.binance.vision through the vendored download code. `workdir` holds scratch downloads."""

    LOOKBACK_DAYS = 5

    def __init__(self, workdir: str, runner: Runner = run_subprocess, carry_series: CarryFetcher = archive_carry_series,
                 exists: Exists = url_exists, clock: Callable[[], dt.datetime] = utcnow,
                 candidate_globs: tuple[str, ...] = T.CANDIDATE_GLOBS):
        self.workdir = workdir
        self.runner, self.carry_series, self.exists, self.clock = runner, carry_series, exists, clock
        self.coins = carry_coins(candidate_globs)

    def probe_urls(self, day: dt.date) -> list[str]:
        d = day.isoformat()
        urls = [f'{BASE_URL}/spot/daily/klines/{s}/5m/{s}-5m-{d}.zip' for s in ('BTCUSDT', 'ETHUSDT')]
        for coin in self.coins:
            s = coin + 'USDT'
            urls += [f'{BASE_URL}/spot/daily/klines/{s}/1d/{s}-1d-{d}.zip',
                     f'{BASE_URL}/futures/um/daily/klines/{s}/1d/{s}-1d-{d}.zip']
        return urls

    def latest_day(self) -> dt.date | None:
        """The newest day, at most LOOKBACK_DAYS back from yesterday, whose daily files are all published."""
        yesterday = self.clock().date() - dt.timedelta(days=1)
        for i in range(self.LOOKBACK_DAYS):
            day = yesterday - dt.timedelta(days=i)
            try:
                if all(self.exists(u) for u in self.probe_urls(day)):
                    return day
            except Exception as e:  # noqa: BLE001 - any network failure is "late", reported as such
                raise MarketError(f'{BASE_URL} unreachable: {e}') from e
        return None

    def load(self, day: dt.date) -> MarketData:
        os.makedirs(self.workdir, exist_ok=True)
        scratch = tempfile.mkdtemp(prefix='fetch-', dir=self.workdir)
        try:
            env = dict(os.environ, VELEZ_PAPER_DATA=scratch)
            try:
                self.runner([sys.executable, '-I', PAPER, 'fetch'], env)
                arrays = {k: np.load(os.path.join(scratch, name)) for k, name in ARRAY_FILES.items()}
            except subprocess.CalledProcessError as e:
                tail = (e.stderr or '').strip().splitlines()[-1:] if isinstance(e.stderr, str) else []
                raise MarketError(f'paper.py fetch failed ({e.returncode}){": " + tail[0] if tail else ""}') from e
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                raise MarketError(f'paper.py fetch failed: {e}') from e
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        arrays = _truncate(arrays, day)
        for key in ('btc', 'eth'):
            a = arrays[key]
            if not len(a) or int(a[-1, 0]) != day_end_ms(day) - BAR_MS:
                last = dt.datetime.fromtimestamp(int(a[-1, 0]) / 1000, dt.timezone.utc) if len(a) else None
                raise MarketError(f'{key.upper()} 5m bars for {day} are incomplete (last bar {last})')
        carry: CarrySeries = {}
        for coin, start in self.coins.items():
            first = start - dt.timedelta(days=1)
            try:
                s = self.carry_series(coin, first, day)
            except Exception as e:  # noqa: BLE001
                raise MarketError(f'{coin} daily closes and funding: {e}') from e
            want = [(first + dt.timedelta(days=i)).isoformat() for i in range((day - first).days + 1)]
            missing = [d for d in want if not s['spot'].get(d) or not s['perp'].get(d)]
            if missing:
                raise MarketError(f'{coin} daily closes missing for {", ".join(missing[-3:])}')
            carry[coin] = s
        return MarketData(day, arrays, carry)
