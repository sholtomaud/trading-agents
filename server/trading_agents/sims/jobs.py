"""What a simulation worker process runs: build the recorded history once, then one job per simulated fund."""
from __future__ import annotations

import dataclasses
import datetime as dt
import functools
import hashlib
import json
import os
from typing import Any

import numpy as np

from .. import config
from ..config import Settings
from ..lab.data import FixtureArchive, SymbolCache
from . import engine
from .market import History, build_history
from .plan import SimPlan
from .store import SimStore, Stopped

CURVE_POINTS = 120          # a run's NAV on the batch page; its replay has every day
SECTIONS = {'lab': config.LabSettings, 'fund': config.FundSettings, 'costs': config.CostSettings, 'ceo': config.CeoSettings}
RISK = ('max_gross_leverage', 'max_trial_drawdown', 'max_floor_drawdown')
WINDOWS = ('train_start', 'validation_start', 'test_start', 'test_end', 'symbols', 'db')     # the simulation sets its own


def pack(settings: Settings) -> dict[str, Any]:
    """The settings a simulated fund runs under, as JSON: the lab's rules, the floors, the costs and the limits."""
    out: dict[str, Any] = {k: {f: v for f, v in dataclasses.asdict(getattr(settings, k)).items() if f not in WINDOWS}
                           for k in SECTIONS}
    out['risk'] = {k: getattr(settings, k) for k in RISK}
    return json.loads(json.dumps(out))


def unpack(saved: dict[str, Any]) -> Settings:
    kw = {k: cls(**saved[k]) for k, cls in SECTIONS.items() if k != 'lab'}
    lab = dict(saved['lab'], room_families=tuple(tuple(r) for r in saved['lab']['room_families']))
    return Settings(lab=config.LabSettings(**lab), **kw, **saved['risk'])


def source(settings: Settings) -> dict[str, Any]:
    """Which recorded prices to simulate from."""
    s = settings.sims
    return dict(root=settings.data_dir, market=settings.market, symbols=list(s.symbols), start=s.history_start.isoformat(),
                end=s.history_end.isoformat(), max_bytes=int(settings.cache_max_gb * 10 ** 9))


def _from_fixtures(cache: SymbolCache) -> History:
    """The recorded test prices hold bitcoin and ether spot and bitcoin's funding only: the futures stand in at the
    spot price, and ether pays bitcoin's funding. Mechanics, for tests and offline use."""
    first, last = dt.date(2025, 1, 1), dt.date(2027, 1, 1)
    return build_history(lambda s, i, m, a, b: cache.bars(s, i, 'spot', a, b),
                         lambda s, a, b: cache.funding('BTCUSDT', a, b), ('BTCUSDT', 'ETHUSDT'), first, last)


def prepare(root: str, market: str, symbols: list[str], start: str, end: str, max_bytes: int) -> dict[str, Any]:
    """Download (or read from the cache) the recorded prices and keep them in one file the runs load."""
    key = hashlib.sha256(json.dumps([market, symbols, start, end]).encode()).hexdigest()[:12]
    path = os.path.join(root, 'sims', f'history-{key}.npz')
    if not os.path.exists(path):
        cache = SymbolCache(root, FixtureArchive() if market == 'fixtures' else None, max_bytes=max_bytes)
        try:
            h = _from_fixtures(cache) if market == 'fixtures' else build_history(
                cache.bars, cache.funding, tuple(symbols), dt.date.fromisoformat(start), dt.date.fromisoformat(end))
        finally:
            cache.close()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f'{path[:-4]}.{os.getpid()}.npz'
        h.save(tmp)
        os.replace(tmp, path)
    h = _history(path)
    return dict(path=path, symbols=list(h.symbols), first=h.first.isoformat(),
                last=(h.first + dt.timedelta(days=h.days - 1)).isoformat(), days=h.days, recorded_for_tests=market == 'fixtures')


@functools.lru_cache(maxsize=1)
def _history(path: str) -> History:
    return History.load(path)


def curve(nav: list[float], points: int = CURVE_POINTS) -> list[list[float]]:
    """[day, NAV] at no more than `points` days, with the first and the last."""
    days = np.unique(np.linspace(0, len(nav) - 1, min(points, len(nav))).round().astype(int))
    return [[int(d), nav[d]] for d in days]


def run(db: str, batch_id: int, n: int) -> dict[str, Any]:
    """Live through one simulated fund and store it. The job's own result is only a receipt."""
    engine.remember_dates()
    store = SimStore(db)
    try:
        batch = store.batch(batch_id)
        me = next((r for r in store.runs(batch_id) if r['n'] == n), None) if batch else None
        if me is None:
            return dict(state='stopped')
        try:
            store.progress(batch_id, n, 0, 0, 0)
            out = engine.simulate(_history(batch['history']['path']), SimPlan(**batch['plan']), unpack(batch['settings']),
                                  me['seed'], dt.date.fromisoformat(batch['start']),
                                  lambda **kw: store.progress(batch_id, n, **kw))
        except Stopped:
            return dict(state='stopped')
        nav, end = out['replay']['nav'], out['summary']['days']
        store.finish(batch_id, n, out['summary'], curve(nav[:end + 1]), out['replay'])
        return dict(state='done')
    finally:
        store.close()
