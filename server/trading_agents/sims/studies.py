"""A study: train the agents once on recorded history, then live through thousands of funds with what they learned.

    preparing    read the recorded prices (jobs.prepare)
    training     the lab's rooms search the recorded days, in groups, side by side (training.py)
    simulating   each fund trades on its own made-up market (engine.trade), CHUNK funds to a job
    done | stopped | failed

What a training found is kept under a key of everything it depends on, so the next study with the same prices and
rules starts simulating at once, unless the owner asks for new agents. A fund is stored as one short row of numbers
(its ending, what each floor and each strategy made, its money by day); its replay is worked out again when somebody
opens it, from the same seed. Shares the file, the worker processes and the one-at-a-time rule of the other
simulations (service.py), and like them never touches the live fund.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import math
import secrets
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from ..ceo.treasury import MONTH_DAYS
from ..config import Settings
from . import engine, jobs, pay, training
from .plan import SimPlan
from .store import SimStore

log = logging.getLogger(__name__)

ACTIVE = ('preparing', 'training', 'simulating')
MAX_FUNDS = 20_000
CHUNK = 25                  # funds to a job: long enough to be worth handing out, short enough to stop soon
POINTS = 61                 # days of a fund's money kept for the chart
TRAINING_VERSION = 2        # raise when training.py changes what it finds
SECONDS = dict(generation=7.0, fund=0.6)     # per agent group and per fund on one worker, until measured
FLOORS = ('directional', 'market_neutral')
HEAD = ('final', 'top_up', 'survived', 'days', 'trading', 'costs', 'held_bitcoin', 'trades') + FLOORS

SCHEMA = """
CREATE TABLE IF NOT EXISTS studies (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    start      TEXT NOT NULL,
    state      TEXT NOT NULL,
    plan       TEXT NOT NULL,
    settings   TEXT NOT NULL,
    history    TEXT,
    error      TEXT,
    job_id     INTEGER,
    training   TEXT,
    pool       TEXT,
    began_at   TEXT,
    ended_at   TEXT
);
CREATE TABLE IF NOT EXISTS trainings (
    key        TEXT NOT NULL,
    room       INTEGER NOT NULL,
    grp        INTEGER NOT NULL,
    agents     INTEGER NOT NULL,
    generation INTEGER NOT NULL DEFAULT 0,
    tried      INTEGER NOT NULL DEFAULT 0,
    tested     INTEGER NOT NULL DEFAULT 0,
    passed     INTEGER NOT NULL DEFAULT 0,
    result     TEXT,
    trained_at TEXT,
    job_id     INTEGER,
    PRIMARY KEY (key, room, grp)
);
CREATE TABLE IF NOT EXISTS funds (
    study_id   INTEGER NOT NULL,
    n          INTEGER NOT NULL,
    row        BLOB NOT NULL,
    trading    BLOB,
    PRIMARY KEY (study_id, n)
) WITHOUT ROWID;
"""


@dataclass(frozen=True)
class StudyPlan:
    funds: int = 5000
    days: int = 365
    randomness: float = 0.25
    agents_per_room: int = 120
    generations: int = 40
    seed: int = 0
    training_seed: int = 0
    everyone: bool = False      # let the best agents of each room trade even if they failed the gate (training.best_of)

    def __post_init__(self):
        for name, lo, hi in (('funds', 1, MAX_FUNDS), ('agents_per_room', 1, 480), ('generations', 1, 500)):
            if not lo <= getattr(self, name) <= hi:
                raise ValueError(f'{name}: enter {lo:,} to {hi:,}')
        self.sim(1)

    def sim(self, warmup: int) -> SimPlan:
        """The plan of one fund: `warmup` days of made-up past for its indicators, then the days it trades."""
        return SimPlan(runs=1, days=self.days, randomness=self.randomness, warmup_days=max(warmup, 240), train_days=30,
                       validation_days=30, test_days=30)


class StudyStore(SimStore):
    """The studies' tables, in the simulations' file."""

    def __init__(self, path: str):
        super().__init__(path)
        self._db.executescript(SCHEMA)
        if 'trading' not in {r['name'] for r in self._all('PRAGMA table_info(funds)')}:      # a file from before pay.py
            self._do('ALTER TABLE funds ADD COLUMN trading BLOB')

    JSON = ('plan', 'settings', 'history', 'pool')

    def add(self, plan: StudyPlan, settings: dict, start: dt.date, now: dt.datetime) -> int:
        with self._lock:
            return int(self._db.execute('INSERT INTO studies (created_at, start, state, plan, settings) VALUES (?, ?, ?, ?, ?)',
                                        (now.isoformat(), start.isoformat(), 'preparing', json.dumps(asdict(plan)),
                                         json.dumps(settings))).lastrowid)

    def study(self, study_id: int) -> dict | None:
        rows = self._all('SELECT * FROM studies WHERE id = ?', study_id)
        return self._study(rows[0]) if rows else None

    def studies(self, active: bool = False) -> list[dict]:
        rows = [self._study(r) for r in self._all('SELECT * FROM studies ORDER BY id DESC')]
        return [s for s in rows if s['state'] in ACTIVE] if active else rows

    def _study(self, r) -> dict[str, Any]:
        return dict(r, **{k: json.loads(r[k]) if r[k] else None for k in self.JSON})

    def update(self, study_id: int, **kw) -> None:
        kw = {k: json.dumps(v) if k in self.JSON else v for k, v in kw.items()}
        self._do(f'UPDATE studies SET {", ".join(f"{k} = ?" for k in kw)} WHERE id = ?', *kw.values(), study_id)

    def remove(self, study_id: int) -> None:
        self._do('DELETE FROM funds WHERE study_id = ?', study_id)
        self._do('DELETE FROM studies WHERE id = ?', study_id)
        self._do('DELETE FROM trainings WHERE key NOT IN (SELECT training FROM studies WHERE training IS NOT NULL)')

    # -- training

    def groups(self, key: str) -> list[dict]:
        return [dict(r) for r in self._all('SELECT key, room, grp, agents, generation, tried, tested, passed, trained_at, job_id, '
                                           'result IS NOT NULL AS done FROM trainings WHERE key = ? ORDER BY grp, room', key)]

    def results(self, key: str) -> list[dict]:
        rows = self._all('SELECT room, grp, result FROM trainings WHERE key = ? AND result IS NOT NULL ORDER BY room, grp', key)
        return [dict(json.loads(r['result']), room=r['room'], group=r['grp']) for r in rows]

    def add_group(self, key: str, room: int, grp: int, agents: int) -> None:
        self._do('INSERT OR IGNORE INTO trainings (key, room, grp, agents) VALUES (?, ?, ?, ?)', key, room, grp, agents)

    def update_group(self, key: str, room: int, grp: int, **kw) -> None:
        self._do(f'UPDATE trainings SET {", ".join(f"{k} = ?" for k in kw)} WHERE key = ? AND room = ? AND grp = ?',
                 *kw.values(), key, room, grp)

    def training_wanted(self, key: str) -> bool:
        return bool(self._all("SELECT 1 FROM studies WHERE training = ? AND state = 'training'", key))

    # -- funds

    def add_fund(self, study_id: int, n: int, row: bytes, trading: bytes | None = None) -> bool:
        """Store one fund while its study still wants it; False once it was stopped or deleted."""
        with self._lock:
            return bool(self._db.execute("INSERT OR REPLACE INTO funds (study_id, n, row, trading) SELECT ?, ?, ?, ? WHERE EXISTS "
                                         "(SELECT 1 FROM studies WHERE id = ? AND state = 'simulating')", (study_id, n, row, trading, study_id)).rowcount)

    def fund_numbers(self, study_id: int, first: int, last: int) -> set[int]:
        return {r[0] for r in self._all('SELECT n FROM funds WHERE study_id = ? AND n BETWEEN ? AND ?', study_id, first, last)}

    def count(self, study_id: int) -> int:
        return int(self._all('SELECT COUNT(*) FROM funds WHERE study_id = ?', study_id)[0][0])

    def funds(self, study_id: int) -> tuple[np.ndarray, np.ndarray]:
        """(the funds' numbers, their rows as one array)."""
        rows = self._all('SELECT n, row FROM funds WHERE study_id = ? ORDER BY n', study_id)
        n = np.array([r['n'] for r in rows], dtype=np.int64)
        return n, np.frombuffer(b''.join(r['row'] for r in rows), dtype=np.float32).reshape(len(rows), -1).astype(float)


    def trading(self, study_id: int) -> np.ndarray:
        """[fund, day]: what trading alone made of each fund's money. Funds from before this was kept are left out."""
        rows = self._all('SELECT trading FROM funds WHERE study_id = ? AND trading IS NOT NULL ORDER BY n', study_id)
        return np.array([np.frombuffer(r['trading'], dtype=np.float32) for r in rows], dtype=float)


# ------------------------------------------------------------------------------ what a worker runs

class Stopped(Exception):
    """Nobody wants this training any more."""


def train_group(db: str, key: str, path: str, settings: dict, room: int, grp: int, agents: int, generations: int, seed: int, of: int) -> dict[str, Any]:
    engine.remember_dates()
    store = StudyStore(db)

    def report(**kw):
        if not store.training_wanted(key):
            raise Stopped('the study was stopped')
        store.update_group(key, room, grp, **kw)
    try:
        try:
            out = training.train(jobs._history(path), jobs.unpack(settings), room, grp, agents, generations, seed, of, report)
        except Stopped:
            return dict(state='stopped')
        store.update_group(key, room, grp, result=json.dumps(out))
        return dict(state='done')
    finally:
        store.close()


def members(study: dict) -> list[dict]:
    """The strategies every fund of the study has, in the order of their numbers in a fund's row."""
    seed = engine._seed_row(study['history']['symbols'], dt.date.fromisoformat(study['start']))
    first = [dict(id=seed['id'], name=seed['name'], floor=seed['floor'], family=seed['family'], discovered_by=None, passed=True)] if seed else []
    return first + list(study['pool'])


def one_fund(study: dict, history, n: int) -> dict[str, Any]:
    plan = StudyPlan(**study['plan'])
    return engine.trade(history, plan.sim(training.WARMUP_DAYS), jobs.unpack(study['settings']), plan.seed * 100_000 + n,
                        dt.date.fromisoformat(study['start']), study['pool'], tuple(study['history']['held']))


def chart_days(days: int) -> np.ndarray:
    return np.unique(np.linspace(0, days, min(POINTS, days + 1)).round().astype(int))


def pack_fund(out: dict[str, Any], strategies: list[dict]) -> bytes:
    s, r = out['summary'], out['replay']
    made = {x['id']: x for x in r['strategies']}
    floors = {f['id']: f['equity'][s['days']] - f['equity'][0] for f in r['floors']}
    head = dict(s, **floors)
    per = [(made[m['id']]['made'], float(len(made[m['id']]['held']))) if m['id'] in made else (0.0, 0.0) for m in strategies]
    return np.array([float(head[k]) for k in HEAD] + [x for p in per for x in p] + [r['nav'][d] for d in chart_days(r['days'])],
                    dtype=np.float32).tobytes()


def pack_trading(out: dict[str, Any]) -> bytes:
    """The fund's money by day before every cost, to the last day even when costs closed it (pay.py)."""
    r = out['replay']
    return (np.array(r['nav_if_kept_open']) + np.array(r['costs'])).astype(np.float32).tobytes()


def fund_chunk(db: str, study_id: int, first: int, last: int) -> dict[str, Any]:
    """Live through funds `first` to `last`. Ones already stored (before a restart) are not run again."""
    engine.remember_dates()
    store = StudyStore(db)
    try:
        study = store.study(study_id)
        if study is None or study['state'] != 'simulating':
            return dict(state='stopped')
        history, strategies, have = jobs._history(study['history']['path']), members(study), store.fund_numbers(study_id, first, last)
        for n in range(first, last + 1):
            if n in have:
                continue
            try:
                out = one_fund(study, history, n)
                row, trading = pack_fund(out, strategies), pack_trading(out)
            except Exception:  # noqa: BLE001 - one fund's failure is logged and counted, the rest still run
                log.exception('study %s: fund %s failed', study_id, n)
                continue
            if not store.add_fund(study_id, n, row, trading):
                return dict(state='stopped')
        return dict(state='done')
    finally:
        store.close()


# ------------------------------------------------------------------------------ the service

class Studies:
    """Runs the studies for SimService, which calls `advance` under its lock once a second."""

    def __init__(self, sims):
        self.sims, self.store = sims, StudyStore(sims.store.path)
        self._told: dict[tuple, Any] = {}
        self._paid: dict[tuple, dict] = {}

    def close(self) -> None:
        self.store.close()

    def start(self, retrain: bool = False, **asked) -> dict:
        from .service import Busy
        rules = self.sims.settings().sims
        plan = StudyPlan(**dict(dict(seed=secrets.randbelow(10 ** 6), agents_per_room=rules.agents_per_room, generations=rules.generations), **asked))
        with self.sims._lock:
            if self.sims.busy():
                raise Busy('Simulations are still running. Stop them or wait until they are done.')
            s, now = self.sims.settings(), self.sims.clock()
            if retrain:
                plan = StudyPlan(**dict(asdict(plan), training_seed=secrets.randbelow(10 ** 6) + 1))
            elif 'training_seed' not in asked:
                plan = StudyPlan(**dict(asdict(plan), training_seed=self._last_seed()))
            sid = self.store.add(plan, jobs.pack(s), now.date(), now)
            job = self.sims.queue.submit(_room(sid), 'history', 'prepare', dict(fn='trading_agents.sims.jobs:prepare', kwargs=jobs.source(s)))
            self.store.update(sid, job_id=job)
        return self.study(sid)

    def _last_seed(self) -> int:
        """The agents of the newest study: they are used again until the owner asks for new ones."""
        for s in self.store.studies():
            if s['training'] and s['pool'] is not None:
                return s['plan']['training_seed']
        return 0

    def stop(self, sid: int) -> dict | None:
        with self.sims._lock:
            s = self.store.study(sid)
            if s is None:
                return None
            if s['state'] in ACTIVE:
                self.store.update(sid, state='stopped', ended_at=self.sims.clock().isoformat())
                self._cancel(sid)
        return self.study(sid)

    def delete(self, sid: int) -> bool:
        with self.sims._lock:
            if self.store.study(sid) is None:
                return False
            self.store.update(sid, state='stopped')
            self._cancel(sid)
            self.store.remove(sid)
        return True

    def _cancel(self, sid: int) -> None:
        while (job := self.sims.queue.claim(_room(sid))) is not None:
            self.sims.queue.fail(job.id, 'stopped by the owner', retry=False)

    # -- keeping it moving

    def advance(self) -> None:
        for s in self.store.studies(active=True):
            getattr(self, f'_{s["state"]}')(s)

    def _fail(self, s: dict, error: str) -> None:
        self.store.update(s['id'], state='failed', error=error, ended_at=self.sims.clock().isoformat())
        self._cancel(s['id'])

    def _preparing(self, s: dict) -> None:
        job = self.sims.queue.get(s['job_id']) if s['job_id'] else None
        if job is None or job.state == 'failed':
            return self._fail(s, f'The recorded prices could not be read: {job.error if job else "they were never asked for"}')
        if job.state != 'done':
            return
        plan, h = StudyPlan(**s['plan']), dict(job.result)
        try:
            history = jobs._history(h['path'])
            w = training.windows(history)
        except ValueError as e:
            return self._fail(s, f'The agents could not be trained: {e}')
        h.update(held=list(w.held), windows=w.as_dict(history))
        key = training_key(h, s['settings'], plan)
        self.store.update(s['id'], history=h, training=key, state='training', began_at=self.sims.clock().isoformat())
        for g in training.groups(jobs.unpack(s['settings']), plan.agents_per_room):
            self.store.add_group(key, g['room'], g['group'], g['agents'])
        for g in self.store.groups(key):
            if not g['done']:
                job_id = self.sims.queue.submit(_room(s['id']), f'group-{g["room"]}-{g["grp"]}', 'train', dict(
                    fn='trading_agents.sims.studies:train_group', kwargs=dict(
                        db=self.store.path, key=key, path=h['path'], settings=s['settings'], room=g['room'], grp=g['grp'],
                        agents=g['agents'], generations=plan.generations, seed=plan.training_seed,
                        of=sum(x['room'] == g['room'] for x in self.store.groups(key)))))
                self.store.update_group(key, g['room'], g['grp'], job_id=job_id, generation=0, tried=0, tested=0, passed=0)

    def _training(self, s: dict) -> None:
        groups = self.store.groups(s['training'])
        for g in groups:
            job = self.sims.queue.get(g['job_id']) if not g['done'] and g['job_id'] else None
            if not g['done'] and (job is None or job.state in ('failed', 'done')):
                return self._fail(s, f'The training failed: {(job and job.error) or "it ended without a result"}')
        if not all(g['done'] for g in groups):
            return
        now = self.sims.clock().isoformat()
        for g in groups:
            if not g['trained_at']:
                self.store.update_group(s['training'], g['room'], g['grp'], trained_at=now)
        self.store.update(s['id'], pool=training.best_of(self.store.results(s['training']), s['plan'].get('everyone', False)),
                          state='simulating', began_at=now)
        n = s['plan']['funds']
        for a in range(1, n + 1, CHUNK):
            self.sims.queue.submit(_room(s['id']), f'funds-{a}', 'simulate', dict(
                fn='trading_agents.sims.studies:fund_chunk', kwargs=dict(db=self.store.path, study_id=s['id'], first=a, last=min(n, a + CHUNK - 1))))

    def _simulating(self, s: dict) -> None:
        c = self.sims.queue.counts().get(_room(s['id']), {})
        if c.get('queued') or c.get('running'):
            return
        done = self.store.count(s['id'])
        if not done:
            return self._fail(s, 'No simulated fund finished. The server’s log says why.')
        self.store.update(s['id'], state='done', ended_at=self.sims.clock().isoformat())

    # -- what the app shows

    def overview(self) -> dict:
        s = self.sims.settings()
        from .service import _costs
        seed = self._last_seed()
        last = next((x for x in self.store.studies() if x['pool'] is not None and x['plan']['training_seed'] == seed), None)
        return dict(enabled=True, busy=self.sims.busy(), max_funds=MAX_FUNDS, funds=StudyPlan.funds, costs=_costs(jobs.pack(s)),
                    start_capital=s.fund.directional_capital + s.fund.market_neutral_capital,
                    trained_at=self._trained_at(last), studies=[self._head(x) for x in self.store.studies()])

    def _trained_at(self, s: dict | None) -> str | None:
        return max((g['trained_at'] for g in self.store.groups(s['training']) if g['trained_at']), default=None) if s else None

    def study(self, sid: int) -> dict | None:
        s = self.store.study(sid)
        return dict(self._head(s), **self._results(s)) if s else None

    def agents(self, sid: int) -> list[dict] | None:
        """Every agent of the study's training, the ones that passed first, then by score."""
        s = self.store.study(sid)
        if s is None:
            return None
        xs = [a for r in self.store.results(s['training']) for a in r['agents']] if s['training'] else []
        order = {'passed': 0, 'failed': 1, 'training': 2, 'replaced': 3}
        return sorted(xs, key=lambda a: (order[a['outcome']], -(a['score'] if a['score'] is not None else -math.inf), a['id']))

    def replay(self, sid: int, n: int) -> dict | None:
        """One fund again, from its seed: the numbers are the ones its row holds."""
        s = self.store.study(sid)
        if s is None or not self.store.fund_numbers(sid, n, n):
            return None
        from .service import _costs
        out = one_fund(s, jobs._history(s['history']['path']), n)
        return dict(out['replay'], batch=sid, n=n, summary=out['summary'], costs_monthly=_costs(s['settings']),
                    outcome=self._results(s)['outcome'])

    def pay(self, sid: int, goal: float | None = None) -> dict | None:
        """How many of the study's funds could pay their CEO, for more money invested and steps of pay up to `goal` a year
        after tax (pay.py). Without funds that kept what it needs, `rows` is empty."""
        s = self.store.study(sid)
        if s is None:
            return None
        rules = self.sims.settings().pay
        goal, saved = goal or rules.goal_after_tax, s['settings']
        key = (sid, self.store.count(sid), goal, rules)
        if key not in self._paid:
            trading = self.store.trading(sid)
            if not len(trading):
                return pay.nothing(goal, rules, s['plan']['days'])
            c = saved['costs']
            running = sum(c[k] for k, _ in LINES if k != 'salary_monthly')
            start = saved['fund']['directional_capital'] + saved['fund']['market_neutral_capital']
            self._paid = dict(list(self._paid.items())[-7:])
            self._paid[key] = pay.answer(trading, start, goal, rules, running, saved['ceo']['default_reserve_months'],
                                         saved['ceo']['close_reserve_months'], c['tax_provision_rate'])
        return self._paid[key]

    def _head(self, s: dict) -> dict:
        from .service import _costs
        h, plan = s['history'], s['plan']
        return dict(id=s['id'], created_at=s['created_at'], state=s['state'], error=s['error'],
                    plan=dict({k: plan[k] for k in ('funds', 'days', 'randomness', 'agents_per_room', 'generations')}, everyone=plan.get('everyone', False)),
                    costs=_costs(s['settings']), finished=self.store.count(s['id']), seconds_left=self._left(s),
                    history=dict(h['windows'], coins=[x.removesuffix('USDT') for x in h['symbols']],
                                 recorded_for_tests=h['recorded_for_tests']) if h else None,
                    training=self._progress(s), outcome=self._results(s)['outcome'])

    def _progress(self, s: dict) -> dict | None:
        groups = self.store.groups(s['training']) if s['training'] else []
        if not groups:
            return None
        gens = s['plan']['generations']
        return dict(agents=sum(g['agents'] for g in groups), share=sum(1.0 if g['done'] else g['generation'] / gens for g in groups) / len(groups),
                    **{k: sum(g[k] for g in groups) for k in ('tried', 'tested', 'passed')}, trained_at=self._trained_at(s))

    def _left(self, s: dict) -> int | None:
        if s['state'] not in ('training', 'simulating') or not s['began_at']:
            return None
        workers = max(1, self.sims.pool.hard_max)
        spent = (self.sims.clock() - dt.datetime.fromisoformat(s['began_at'])).total_seconds()
        if s['state'] == 'simulating':
            done, todo = self.store.count(s['id']), s['plan']['funds']
            return round((todo - done) * (spent / done if done >= CHUNK else SECONDS['fund'] / workers))
        groups, gens = self.store.groups(s['training']), s['plan']['generations']
        share = self._progress(s)['share']
        train = spent * (1 - share) / share if share > 0.1 else (1 - share) * len(groups) * gens * SECONDS['generation'] / min(workers, len(groups))
        return round(train + s['plan']['funds'] * SECONDS['fund'] / workers)

    def _results(self, s: dict) -> dict:
        """Everything the page says about the funds that finished, worked out once for each count of them."""
        n = self.store.count(s['id'])
        if not n:
            return dict(outcome=None, floors=[], spend=[], band=[], lines=[])
        key = (s['id'], n)
        if key not in self._told:
            self._told = {k: v for k, v in self._told.items() if k[0] != s['id']}
            self._told[key] = results(s, *self.store.funds(s['id']), tried=(self._progress(s) or {}).get('tried', 0))
        return self._told[key]


def results(s: dict, numbers: np.ndarray, rows: np.ndarray, tried: int = 0) -> dict:
    from .service import outcome
    strategies, k = members(s), len(HEAD)
    head = {name: rows[:, i] for i, name in enumerate(HEAD)}
    capital = s['settings']['fund']['directional_capital'] + s['settings']['fund']['market_neutral_capital']
    told = outcome([dict(final=float(head['final'][i]), top_up=float(head['top_up'][i]), survived=bool(head['survived'][i]), start_capital=capital,
                         trading=float(head['trading'][i]), costs=float(head['costs'][i]), held_bitcoin=float(head['held_bitcoin'][i]), trials=0)
                    for i in range(len(rows))], [int(n) for n in numbers])
    told['trials'] = tried
    made = {m['id']: rows[:, k + 2 * i] for i, m in enumerate(strategies)}
    days = {m['id']: rows[:, k + 2 * i + 1] for i, m in enumerate(strategies)}
    floors = []
    for fid in FLOORS:
        mine = [m for m in strategies if m['floor'] == fid]
        agents = [dict(_spread(made[m['id']]), id=m['id'], name=m['name'], family=m['family'], agent=m['discovered_by'], passed=m['passed'],
                       traded=int((days[m['id']] > 0).sum())) for m in mine]
        rest = head[fid] - sum((made[m['id']] for m in mine), np.zeros(len(rows)))
        floors.append(dict(_spread(head[fid]), id=fid, name=engine.B.FLOOR_NAMES[fid], other=round(float(rest.mean()), 2),
                           agents=sorted(agents, key=lambda a: -a['average'])))
    at, nav = chart_days(s['plan']['days']), rows[:, k + 2 * len(strategies):]
    band = [[int(d), *(round(float(x), 2) for x in np.percentile(nav[:, i], (10, 50, 90)))] for i, d in enumerate(at)]
    where = {int(n): i for i, n in enumerate(numbers)}
    lines = [dict(pick=p, n=n, points=[[int(d), round(float(nav[where[n], i]), 2)] for i, d in enumerate(at)
                                       if d <= head['days'][where[n]]]) for p, n in told['picks'].items()]
    return dict(outcome=told, floors=floors, spend=_spend(s['settings']['costs'], head), band=band, lines=lines)


def _spread(x: np.ndarray) -> dict[str, float]:
    low, high = np.percentile(x, (10, 90))
    return dict(average=round(float(x.mean()), 2), low=round(float(low), 2), high=round(float(high), 2), won=int((x > 0.5).sum()))


LINES = (('salary_monthly', 'Your salary'), ('hosting_monthly', 'Hosting'), ('tokens_monthly_budget', 'AI budget'),
         ('compute_monthly', 'Computers'), ('other_monthly', 'Other'))


def _spend(costs: dict, head: dict[str, np.ndarray]) -> list[dict]:
    """What the average fund paid for, adding up to its whole costs; the rest of them is the tax provision."""
    months = float(head['days'].mean()) / MONTH_DAYS
    out = [dict(label=label, average=round(costs[key] * months, 2)) for key, label in LINES if costs[key] > 0]
    tax = float(head['costs'].mean()) - sum(costs[key] for key, _ in LINES) * months
    if tax >= 0.5:
        out.append(dict(label='Set aside for tax', average=round(tax, 2)))
    return out


def _room(sid: int) -> str:
    return f'study-{sid}'


def training_key(history: dict, settings: dict, plan: StudyPlan) -> str:
    """Everything a training's result depends on."""
    lab = {k: v for k, v in settings['lab'].items() if k not in ('enabled', 'agents_per_room', 'generation_seconds', 'tick_seconds', 'seed')}
    what = [TRAINING_VERSION, history['path'], history['held'], lab, settings['fund'], plan.agents_per_room, plan.generations, plan.training_seed]
    return hashlib.sha256(json.dumps(what, sort_keys=True).encode()).hexdigest()[:16]
