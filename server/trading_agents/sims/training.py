"""Training on recorded history: what the agents learn before thousands of funds are simulated (studies.py).

The live lab (lab/rooms.py), with its gate and the room managers' and floor supervisors' tuning (pool.py), searches the
prices as they were recorded, in order:

    warm-up | train | validation | test | held out

The newest recorded days are held out: the simulated funds trade on them, shuffled, and nothing here can read them.
One day of training is one generation of every agent, after which the bars are tuned as they are live, inside the same
bounds. A strategy joins the funds only by passing the live gate, once, on the test window.

Agents train in groups of GROUP, each a small lab of its own, so that a batch uses every processor. A group shares its
archive and its tuning with no other, and has its part of the room's daily budget of final tests.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import functools
import math
import uuid
from types import SimpleNamespace
from typing import Any, Callable

import numpy as np

from ..config import MINUTE_FAMILIES, Settings
from ..lab import work
from ..lab.gate import floor_of
from ..lab.methods.simulator import resample
from ..lab.rooms import Lab
from ..lab.types import Bars, Funding
from ..pool import graduate_row
from .engine import Clock, _Fund
from .market import HOUR_MS, STEP_MS, History, day_ms

GROUP = 40                                          # agents that train together
WARMUP_DAYS = 240                                   # indicators only (the trend family needs 230 days)
SHARES = (('train', 0.40), ('validation', 0.25), ('test', 0.35))     # of the days between the warm-up and the held-out ones
MIN_WINDOW = 30
RUNNERS_UP = 3                                      # a room's best agents that did not pass, for `best_of`
HOLDOUT = 0.25


@dataclasses.dataclass(frozen=True)
class Windows:
    train: dt.date
    validation: dt.date
    test: dt.date
    end: dt.date                 # the first held-out day
    warmup: int
    held: tuple[int, int]        # the held-out days, as indexes into the history

    def as_dict(self, history: History) -> dict[str, str]:
        return dict(first=self.train.isoformat(), last=(self.end - dt.timedelta(days=1)).isoformat(),
                    held_first=self.end.isoformat(), held_last=history.last.isoformat())


def windows(history: History) -> Windows:
    """The split of the recorded days. ValueError when there are too few."""
    held = round(history.days * HOLDOUT)
    before = history.days - held
    warmup = min(WARMUP_DAYS, before // 4)          # short only for the small recording the tests use
    days = before - warmup
    sizes = [int(days * share) for _, share in SHARES]
    if min(sizes) < MIN_WINDOW:
        raise ValueError(f'{history.days} recorded days are too few to train on: at least {math.ceil(MIN_WINDOW / 0.25 / 0.75 / (1 - HOLDOUT))} are needed')
    end = history.first + dt.timedelta(days=before)
    test = end - dt.timedelta(days=sizes[2])
    validation = test - dt.timedelta(days=sizes[1])
    return Windows(history.first + dt.timedelta(days=warmup), validation, test, end, warmup, (before, history.days))


class Recorded:
    """The recorded prices up to `end`, answering as lab.data.SymbolCache does. Days from `end` on don't exist here."""

    def __init__(self, history: History, end: dt.date):
        self.history, self.end = history, day_ms(end)
        self._bars: dict[tuple[str, str, str], np.ndarray] = {}

    def _cut(self, a: np.ndarray, start: dt.date, end: dt.date) -> np.ndarray:
        lo, hi = np.searchsorted(a[:, 0], (day_ms(start), min(day_ms(end), self.end)))
        return a[lo:hi]

    def bars(self, symbol: str, interval: str, market: str, start: dt.date, end: dt.date) -> Bars:
        if interval not in STEP_MS:
            raise ValueError(f'the recorded history has no {interval} bars')
        hours = self.history.bars.get((symbol, market))
        if hours is None:
            return Bars(symbol, interval, market, np.zeros((0, 7)))
        key = (symbol, interval, market)
        if key not in self._bars:
            known = hours[:int(np.searchsorted(hours[:, 0], self.end))]
            self._bars[key] = resample(known, HOUR_MS, STEP_MS[interval])
        return Bars(symbol, interval, market, self._cut(self._bars[key], start, end))

    def funding(self, symbol: str, start: dt.date, end: dt.date) -> Funding:
        return Funding(symbol, self._cut(self.history.funding.get(symbol, np.zeros((0, 2))), start, end))


def rooms_of(settings: Settings) -> list[tuple[str, ...]]:
    """The families of each live room that can train on hourly bars, in the live lab's order."""
    rooms = [tuple(f for f in settings.lab.families_of(i) if f not in MINUTE_FAMILIES) for i in range(settings.lab.rooms)]
    rooms = [r for r in rooms if r] or list(type(settings.lab)().room_families)
    return rooms + [('explorer',)] * settings.lab.explorer_rooms


def groups(settings: Settings, agents_per_room: int) -> list[dict[str, int]]:
    """The jobs of one training: [{room, group, agents}]. The first groups come first, so every room has started early."""
    out = []
    for g in range(math.ceil(agents_per_room / GROUP)):
        for room in range(len(rooms_of(settings))):
            out.append(dict(room=room, group=g, agents=min(GROUP, agents_per_room - g * GROUP)))
    return out


def best_of(results: list[dict], everyone: bool) -> list[dict]:
    """The strategies the funds get: the agents that passed the gate, as in the live fund. With `everyone`, each room also
    sends its best agents by validation score that did not pass, up to RUNNERS_UP in all, to see what a looser gate would do."""
    pool = [x for r in results for x in r['pool']]
    if not everyone:
        return pool
    for room in sorted({r['room'] for r in results}):
        spare = [x for r in results if r['room'] == room for x in r['runners_up']]
        free = RUNNERS_UP - sum(x['room'] == room + 1 for x in pool)
        pool += sorted(spare, key=lambda x: (-x['score'], x['id']))[:max(0, free)]
    return pool


def _agent_id(lab_id: str, room: int, group: int) -> str:
    """Each group counts its agents from 1: r1-0007 of group 2 in room 3 becomes r3-2007."""
    return f'r{room + 1}-{group * 1000 + int(lab_id.rsplit("-", 1)[1]):04d}'


def train(history: History, settings: Settings, room: int, group: int, agents: int, generations: int, seed: int, of: int = 1,
          progress: Callable[..., None] | None = None) -> dict[str, Any]:
    """Train one group of the `of` in its room: {'pool': strategies that passed, 'agents': every agent's record, counts}. Deterministic."""
    w, families = windows(history), rooms_of(settings)[room]
    root = f'training-{uuid.uuid4().hex}'
    lab_settings = dataclasses.replace(
        settings.lab, enabled=True, rooms=1, minute_rooms=0, explorer_rooms=0, room_families=(families,), agents_per_room=agents,
        symbols=history.symbols, train_start=w.train, validation_start=w.validation, test_start=w.test, test_end=w.end,
        history_days=w.warmup, generation_seconds=86400.0,
        seed=int(np.random.SeedSequence([seed, room, group]).generate_state(1)[0]))
    s = dataclasses.replace(settings, lab=lab_settings, data_dir=root, market='sim',
                            compute=dataclasses.replace(settings.compute, db=':memory:'),
                            fund=dataclasses.replace(settings.fund, db=':memory:',
                                                     tests_per_room_per_day=max(1, round(settings.fund.tests_per_room_per_day / of))))
    clock = Clock(dt.datetime.combine(w.end, dt.time(), dt.timezone.utc))
    work.WORLDS[root] = Recorded(history, w.end)
    lab = fund = None
    try:
        lab = Lab(s, clock=clock)
        fund = _Fund(SimpleNamespace(settings=s, lab=lab, pool=None, source=None, ceo=None), clock)
        lab.setup()
        for g in range(generations):
            lab.tick()
            while lab.drain_inline():
                lab.tick()
            fund.tune_rooms(clock.now)
            fund.tune_gate(clock.now)
            clock.now += dt.timedelta(days=1)
            if progress:
                tests, passed = lab.gate.counts('room-1')
                progress(generation=g + 1, tried=lab.ledger.count(), tested=tests, passed=passed)
        return _learned(lab, fund, families, room, group)
    finally:
        for x in (fund, lab):
            if x is not None:
                x.close()
        work.WORLDS.pop(root, None)
        work.clear_cache()


def _learned(lab: Lab, fund: _Fund, families, room: int, group: int) -> dict[str, Any]:
    name = functools.partial(_agent_id, room=room, group=group)
    universe = list(lab.rooms()[0]['universe'])
    pool = []
    for g in lab.gate.graduates():
        row = graduate_row(dict(g, agent_id=name(g['agent_id'])), None)
        pool.append(dict({k: row[k] for k in ('id', 'name', 'floor', 'family', 'source', 'discovered_by', 'params', 'symbols')},
                         universe=universe, room=room + 1, passed=True, score=None))
    agents, runners_up = [], []
    for a in lab.store.agents():
        gates = lab.gate.results(agent_id=a.id)
        if a.state != 'graduated' and (a.best_validation or 0.0) > 0:
            trial = lab.ledger.get(a.best_validation_trial)
            runners_up.append(dict(id=f'{a.family}-{name(a.id)}', name=f'{a.family} \u00b7 {name(a.id)}', floor=floor_of(a.family, trial.params), family=a.family,
                                   source='lab', discovered_by=name(a.id), params=trial.params, symbols=list(trial.symbols),
                                   universe=universe, room=room + 1, passed=False, score=a.best_validation))
        last = gates[-1] if gates else None
        agents.append(dict(
            id=name(a.id), room=room + 1, family=a.family, generations=a.generation, tried=a.trials,
            score=None if a.best_validation is None else round(a.best_validation, 2), tests=len(gates),
            outcome='passed' if a.state == 'graduated' else 'replaced' if a.state == 'retired' else 'failed' if gates else 'training',
            why=None if last is None or last['passed'] else '. '.join(r['text'] for r in last['reasons'] if not r['passed'])))
    tests, passed = lab.gate.counts('room-1')
    runners_up = sorted(runners_up, key=lambda x: (-x['score'], x['id']))[:RUNNERS_UP]
    return dict(pool=pool, runners_up=runners_up, agents=agents, tried=lab.ledger.count(), tested=tests, passed=passed,
                bars=dict(validation=lab.min_validation_sharpe, test=lab.gate.min_sharpe))
