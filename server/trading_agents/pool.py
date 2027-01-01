"""The shared strategy pool and the service behind the fund API (docs/rooms-plan.md, Amendment 2).

`PoolStore` keeps, in one SQLite file (`[fund] db`, default <data dir>/fund.sqlite3):

    strategies   every strategy in a floor's pool: seeds and lab graduates, frozen as they joined
    forward      each lab strategy's forward equity and benchmark, replayed from its data cut-off
    tuning       the gate settings the bots tuned (current value and who set it)
    tuning_log   every change, with its reason
    holdings     what each strategy held at each daily close, as first seen: the traders' risk decisions
                 read it, so a decision once made never changes
    announced    every pool decision already written to the event log (so it is written once)
    meta         key/value

`FundService` is `ctx.fund`. It

  * syncs the pool: the paper trials become *seed* strategies (velez_gate and trend on Directional,
    carry on Market-neutral), with their forward equity taken from the trial; every gate graduate
    (lab/gate.py) joins its floor's pool as a *lab* strategy;
  * replays each lab strategy forward from its data cut-off to the latest complete archive day
    (lab/forward.py), with full costs, on the job pool when there is one and on a worker thread
    otherwise, so the event loop never waits for it;
  * builds the book (fund.py) that the API serves, again whenever the pool or the trials change;
  * tunes the gate once a day inside the [tuning] bounds: the room manager moves
    min_validation_sharpe toward a test-window budget, the floor supervisor moves gate_min_sharpe on
    how graduates do forward. The lab and its gate use the tuned values.

The database is opened on first use, so a server that never asks for the fund writes nothing.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import os
import sqlite3
import statistics
import threading
from typing import Any, Callable

from . import exposure as X
from . import fund as B
from . import risk_calls as RC
from . import trials as T
from .briefing import briefing

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS strategies (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, floor TEXT NOT NULL, family TEXT NOT NULL, source TEXT NOT NULL,
    discovered_by TEXT, params TEXT NOT NULL, symbols TEXT NOT NULL, code_hash TEXT, frozen_on TEXT NOT NULL,
    forward_start TEXT NOT NULL, trial_id TEXT, backtest TEXT NOT NULL, history_start TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS forward (
    strategy_id TEXT PRIMARY KEY, end_day TEXT NOT NULL, equity TEXT NOT NULL, benchmark TEXT, trades INTEGER NOT NULL,
    note TEXT, updated_at TEXT NOT NULL, positions TEXT);
CREATE TABLE IF NOT EXISTS tuning (
    name TEXT PRIMARY KEY, value REAL NOT NULL, set_by TEXT NOT NULL, changed_at TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS tuning_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, name TEXT NOT NULL, old REAL NOT NULL, new REAL NOT NULL,
    by TEXT NOT NULL, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS holdings (
    strategy_id TEXT NOT NULL, day TEXT NOT NULL, gross REAL NOT NULL, net REAL NOT NULL, PRIMARY KEY (strategy_id, day));
CREATE TABLE IF NOT EXISTS announced (key TEXT PRIMARY KEY, ts TEXT NOT NULL);
"""

FORWARD_FN = 'trading_agents.lab.forward:replay'
FORWARD_ROOM = 'floors'          # the job pool's queue name for forward replays
RETRY_SECONDS = 3600.0           # a replay that came back short of the latest day is asked again after this
HISTORY_SHOWN = 100
MONEY_KINDS = ('rebalanced', 'risk_call', 'capital_split')     # decisions about the fund's money
SEED_FLOOR = {'carry': 'market_neutral'}
LABELS = {'min_validation_sharpe': 'Validation Sharpe a candidate needs to reach the test window',
          'gate_min_sharpe': 'Test-window Sharpe a candidate needs to graduate',
          'gate_min_trades': 'Test-window trades a candidate needs to graduate'}


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _parse_ts(x: str | None) -> dt.datetime | None:
    if not x:
        return None
    t = dt.datetime.fromisoformat(str(x).replace('Z', '+00:00'))
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def _points(xs) -> list[tuple[dt.date, float]]:
    return [(B._date(d), float(v)) for d, v in xs or []]


class PoolStore:
    def __init__(self, path: str):
        self.path = path
        if os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self.db.row_factory = sqlite3.Row
        if path != ':memory:':
            self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)
        if 'positions' not in {r['name'] for r in self.db.execute('PRAGMA table_info(forward)')}:
            self.db.execute('ALTER TABLE forward ADD COLUMN positions TEXT')    # a file from before /ws/live
        self.db.commit()
        self._lock = threading.RLock()
        self.version = 0

    def close(self) -> None:
        self.db.close()

    def _write(self, sql: str, args: tuple = ()) -> None:
        with self._lock, self.db:
            self.db.execute(sql, args)
            self.version += 1

    def add_strategy(self, s: dict) -> bool:
        """Add a strategy once; it is frozen from then on. True when it is new."""
        with self._lock, self.db:
            cur = self.db.execute(
                'INSERT OR IGNORE INTO strategies (id, name, floor, family, source, discovered_by, params, symbols,'
                ' code_hash, frozen_on, forward_start, trial_id, backtest, history_start, created_at)'
                ' VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (s['id'], s['name'], s['floor'], s['family'], s['source'], s['discovered_by'], json.dumps(s['params']),
                 json.dumps(s['symbols']), s['code_hash'], s['frozen_on'].isoformat(), s['forward_start'].isoformat(),
                 s['trial_id'], json.dumps(s['backtest'], default=str), s.get('history_start'), s['created_at']))
            if cur.rowcount:
                self.version += 1
            return bool(cur.rowcount)

    def strategies(self, source: str | None = None) -> list[dict]:
        q, args = 'SELECT * FROM strategies', ()
        if source:
            q, args = q + ' WHERE source = ?', (source,)
        with self._lock:
            rows = self.db.execute(q + ' ORDER BY id', args).fetchall()
        return [dict(r, params=json.loads(r['params']), symbols=json.loads(r['symbols']),
                     backtest=json.loads(r['backtest']), frozen_on=dt.date.fromisoformat(r['frozen_on']),
                     forward_start=dt.date.fromisoformat(r['forward_start'])) for r in rows]

    def set_forward(self, sid: str, end: dt.date, out: dict, now: dt.datetime) -> None:
        note = out.get('error') or out.get('warming') or (
            'missing data: ' + ', '.join(out['missing']) if out.get('missing') else None)
        self._write('INSERT OR REPLACE INTO forward (strategy_id, end_day, equity, benchmark, trades, note, updated_at,'
                    ' positions) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                    (sid, end.isoformat(), json.dumps(out.get('equity') or []),
                     json.dumps(out['benchmark']) if out.get('benchmark') else None, int(out.get('trades') or 0),
                     note, now.isoformat(), json.dumps(out.get('positions'))))

    def forward(self, sid: str) -> dict | None:
        with self._lock:
            r = self.db.execute('SELECT * FROM forward WHERE strategy_id = ?', (sid,)).fetchone()
        if r is None:
            return None
        return dict(end_day=dt.date.fromisoformat(r['end_day']), equity=json.loads(r['equity']),
                    benchmark=json.loads(r['benchmark']) if r['benchmark'] else None, trades=r['trades'],
                    note=r['note'], updated_at=_parse_ts(r['updated_at']),
                    positions=json.loads(r['positions']) if r['positions'] else None,
                    has_positions=r['positions'] is not None)

    def add_holding(self, sid: str, day: dt.date, gross: float, net: float) -> None:
        """Positions at a close, over the strategy's equity. The first record of a close stands."""
        with self._lock, self.db:
            self.db.execute('INSERT OR IGNORE INTO holdings (strategy_id, day, gross, net) VALUES (?, ?, ?, ?)',
                            (sid, day.isoformat(), gross, net))

    def holdings(self) -> dict[str, dict[dt.date, tuple[float, float]]]:
        with self._lock:
            rows = self.db.execute('SELECT * FROM holdings').fetchall()
        out: dict[str, dict[dt.date, tuple[float, float]]] = {}
        for r in rows:
            out.setdefault(r['strategy_id'], {})[dt.date.fromisoformat(r['day'])] = (r['gross'], r['net'])
        return out

    def tuned(self) -> dict[str, dict]:
        with self._lock:
            return {r['name']: dict(r) for r in self.db.execute('SELECT * FROM tuning')}

    def change(self, name: str, old: float, new: float, by: str, reason: str, now: dt.datetime) -> None:
        with self._lock, self.db:
            self.db.execute('INSERT OR REPLACE INTO tuning (name, value, set_by, changed_at, reason) VALUES (?, ?, ?, ?, ?)',
                            (name, new, by, now.isoformat(), reason))
            self.db.execute('INSERT INTO tuning_log (ts, name, old, new, by, reason) VALUES (?, ?, ?, ?, ?, ?)',
                            (now.isoformat(), name, old, new, by, reason))
            self.version += 1

    def history(self, limit: int = HISTORY_SHOWN) -> list[dict]:
        with self._lock:
            rows = self.db.execute('SELECT * FROM tuning_log ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
        return [dict(ts=_parse_ts(r['ts']), name=r['name'], old=r['old'], new=r['new'], by=r['by'], reason=r['reason'])
                for r in rows]

    def announced(self) -> set[str]:
        with self._lock:
            return {r[0] for r in self.db.execute('SELECT key FROM announced')}

    def mark_announced(self, keys: list[str], now: dt.datetime) -> None:
        """Record keys as written to the event log. Not a pool change: the book is not rebuilt."""
        with self._lock, self.db:
            self.db.executemany('INSERT OR IGNORE INTO announced (key, ts) VALUES (?, ?)',
                                [(k, now.isoformat()) for k in keys])

    def tuning_log(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.db.execute('SELECT * FROM tuning_log ORDER BY id')]

    def meta(self, key: str) -> str | None:
        with self._lock:
            r = self.db.execute('SELECT value FROM meta WHERE key = ?', (key,)).fetchone()
        return r[0] if r else None

    def set_meta(self, key: str, value: str) -> None:
        with self._lock, self.db:
            self.db.execute('INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)', (key, value))


# ------------------------------------------------------------------------------- seeds and graduates

def _params_summary(params: dict) -> str:
    from .lab.rooms import params_summary
    return params_summary(params)


def seed_rows(source: Any) -> list[dict]:
    """The paper trials as seed strategies, with their candidates' frozen test-window results."""
    cands = getattr(source, '_cands', None) or T.load_candidates()
    out = []
    for tid in source.trial_ids():
        c = cands.get(tid)
        if c is None:
            continue
        engine = c['engine']
        test = c.get('test') or {}
        strat = test.get('strategy', test)
        split = (c.get('splits') or {}).get('test') or [None, None]
        params = {k: v for k, v in c.items() if k not in ('name', 'engine', 'why', 'caveat', 'trial_start', 'trial_days',
                                                          'frozen_on', 'splits', 'test', 'trials')}
        symbols = ([f'{x}USDT' for x in c.get('coins') or ['BTC']] if engine == 'carry' else [T.DIRECTIONAL_SYMBOL])
        ret = strat.get('total_return')
        start = dt.date.fromisoformat(c['trial_start'])
        out.append(dict(
            id=tid, name=c['name'], floor=SEED_FLOOR.get(engine, 'directional'), family=engine, source='seed',
            discovered_by='velez-agent', params=params, symbols=symbols, code_hash=None,
            frozen_on=dt.date.fromisoformat(c.get('frozen_on') or c['trial_start']), forward_start=start, trial_id=tid,
            backtest=dict(window_start=split[0], window_end=split[1], sharpe=strat.get('sharpe'),
                          return_pct=ret * 100 if ret is not None else None, trades=strat.get('trades'),
                          deflated_sharpe=None, n_trials=c.get('trials')),
            created_at=dt.datetime.combine(start, dt.time(), dt.timezone.utc).isoformat()))
    return out


def graduate_row(g: dict, history_start: str | None) -> dict:
    """A gate graduate as a lab strategy of its floor's pool, frozen as it graduated."""
    test = g.get('test') or {}
    win = (g.get('windows') or {}).get('test') or {}
    ret = test.get('total_return')
    created = _parse_ts(g['created_at'])
    return dict(
        id=f"{g['family']}-{g['agent_id']}", name=f"{g['family']} \u00b7 {g['agent_id']}", floor=g['floor'],
        family=g['family'], source='lab', discovered_by=g['agent_id'], params=g['params'], symbols=list(g['symbols']),
        code_hash=g['code_hash'], frozen_on=created.date(), forward_start=dt.date.fromisoformat(str(g['data_cutoff'])),
        trial_id=None,
        backtest=dict(window_start=win.get('start'), window_end=win.get('end'), sharpe=test.get('sharpe'),
                      return_pct=ret * 100 if ret is not None else None, trades=test.get('trades'),
                      deflated_sharpe=g.get('deflated_sharpe'), n_trials=g.get('n_trials')),
        history_start=history_start, created_at=created.isoformat())


# ------------------------------------------------------------------------------- the service

class FundService:
    def __init__(self, ctx: Any, clock: Callable[[], dt.datetime] = utcnow):
        self.ctx, self.clock = ctx, clock
        self._store: PoolStore | None = None
        self._lock = threading.RLock()
        self._book: B.Book | None = None
        self._book_key: Any = None
        self._applied = False

    @property
    def settings(self):
        return self.ctx.settings

    @property
    def store(self) -> PoolStore:
        with self._lock:
            if self._store is None:
                self._store = PoolStore(self.settings.fund_db)
            return self._store

    def close(self) -> None:
        if self._store is not None:
            self._store.close()
            self._store = None

    def store_strategies(self) -> list[dict]:
        return self.store.strategies()

    # -- the pool

    def sync(self) -> list[str]:
        """Seeds from the trials, graduates from the lab's gate. Returns the ids that are new."""
        new = []
        for row in seed_rows(self.ctx.source):
            if self.store.add_strategy(row):
                new.append(row['id'])
        lab = self.ctx.lab
        if lab is not None:
            hist = self.settings.lab.history_start.isoformat()
            for g in lab.gate.graduates():
                row = graduate_row(g, hist)
                if self.store.add_strategy(row):
                    new.append(row['id'])
                    log.info('strategy pool: %s joins the %s floor', row['id'], row['floor'])
        self._apply_tuning()
        return new

    def forward_end(self) -> dt.date:
        """The day after the latest complete archive day (the forward window's exclusive end)."""
        today = self.clock().astimezone(dt.timezone.utc).date()
        s = self.settings
        if s.market != 'fixtures':
            return today
        cutoff = s.market_cutoff
        if cutoff is None:
            from .lab.data import FixtureArchive
            cutoff = FixtureArchive()._arrays[2]
        return min(today, cutoff + dt.timedelta(days=1))

    def due(self) -> list[str]:
        """Lab strategies whose forward curve is not replayed up to the latest complete day."""
        end, now = self.forward_end(), self.clock()
        out = []
        for s in self.store.strategies('lab'):
            f = self.store.forward(s['id'])
            # A curve stored before positions were is replayed once more, to learn what it holds.
            if f is None or f['end_day'] < end or not f['has_positions']:
                out.append(s['id'])
                continue
            last = B._date(f['equity'][-1][0]) if f['equity'] else None
            short = last is None or last < end - dt.timedelta(days=1)
            if short and f['end_day'] == end and s['forward_start'] < end - dt.timedelta(days=1) and \
                    (now - f['updated_at']).total_seconds() >= RETRY_SECONDS:
                out.append(s['id'])
        return out

    def _kwargs(self, s: dict, end: dt.date) -> dict:
        st = self.settings
        data = dict(root=st.data_dir, market=st.market, history_start=s['history_start'] or st.lab.history_start.isoformat(),
                    end=end.isoformat(), max_bytes=int(st.cache_max_gb * 10 ** 9))
        return dict(family=s['family'], universe=list(s['symbols']), params=s['params'],
                    start=s['forward_start'].isoformat(), end=end.isoformat(), data=data)

    def replay_inline(self, ids: list[str]) -> None:
        """Replay in this thread (tests, and the server's worker thread when there is no job pool)."""
        from .lab.forward import replay
        end = self.forward_end()
        by_id = {s['id']: s for s in self.store.strategies('lab')}
        for sid in ids:
            s = by_id.get(sid)
            if s is None:
                continue
            try:
                out = replay(**self._kwargs(s, end))
            except Exception as e:  # noqa: BLE001 - one strategy's failure is recorded, the rest still run
                out = {'error': f'{type(e).__name__}: {e}'}
            self._record(sid, end, out)

    def _record(self, sid: str, end: dt.date, out: dict) -> None:
        if out.get('code_hash') and out['code_hash'] != next(
                (s['code_hash'] for s in self.store.strategies('lab') if s['id'] == sid), out['code_hash']):
            log.warning('strategy pool: %s replays on code that changed since it was frozen', sid)
        if 'error' in out or 'missing' in out:
            log.warning('strategy pool: %s forward replay: %s', sid, out.get('error') or out.get('missing'))
        self.store.set_forward(sid, end, out, self.clock())

    async def replay(self, ids: list[str]) -> None:
        """Replay off the event loop: on the job pool when there is one, else on a worker thread."""
        pool = self.ctx.pool
        if not ids:
            return
        if pool is None or not hasattr(pool, 'queue'):
            await asyncio.to_thread(self.replay_inline, ids)
            return
        end = self.forward_end()
        by_id = {s['id']: s for s in self.store.strategies('lab')}
        jobs = {pool.queue.submit(FORWARD_ROOM, sid, 'forward', {'fn': FORWARD_FN, 'kwargs': self._kwargs(by_id[sid], end)}): sid
                for sid in ids if sid in by_id}
        while jobs:
            await asyncio.sleep(2.0)
            for jid, sid in list(jobs.items()):
                job = pool.queue.get(jid)
                if job is None or job.state in ('queued', 'running'):
                    continue
                out = job.result if job.state == 'done' else {'error': job.error or 'job failed'}
                self._record(sid, end, out or {'error': 'no result'})
                pool.queue.compact(jid)
                del jobs[jid]

    # -- the book

    def _records(self) -> list[B.Record]:
        src = self.ctx.source
        out = []
        for s in self.store.strategies():
            if s['source'] == 'seed':
                t = src.trial(s['trial_id'])
                if t is None:
                    continue
                equity = list(t.equity)
                bench = dict(name=t.benchmark.name, equity=list(t.benchmark.equity)) if t.benchmark else None
                trades = t.trade_count
                positions = X.seed_positions(t, src.trades(t.id))
            else:
                f = self.store.forward(s['id']) or {}
                equity = _points(f.get('equity'))
                b = f.get('benchmark')
                bench = dict(name=b.get('name', 'buy-and-hold'), equity=_points(b.get('equity'))) if b else None
                trades = int(f.get('trades') or 0)
                positions = f.get('positions')
            out.append(B.Record(id=s['id'], name=s['name'], floor=s['floor'], family=s['family'], source=s['source'],
                                discovered_by=s['discovered_by'], symbols=s['symbols'], params=s['params'],
                                params_summary=_params_summary(s['params']), code_hash=s['code_hash'],
                                frozen_on=s['frozen_on'], forward_start=s['forward_start'], trial_id=s['trial_id'],
                                backtest=s['backtest'], equity=equity, benchmark=bench, trades=trades,
                                created_at=s['created_at'], positions=positions))
            if positions is not None and equity and equity[-1][1] > 0:
                sides = [(p['value'], 1 if p['side'] == 'long' else -1) for p in positions]
                self.store.add_holding(s['id'], B._date(equity[-1][0]), sum(v for v, _ in sides) / equity[-1][1],
                                       sum(v * k for v, k in sides) / equity[-1][1])
        kept = self.store.holdings()
        for r in out:
            r.closes = kept.get(r.id, {})
        return out

    def _risk(self) -> RC.RiskCalls:
        """The traders decide on risk from the first close after the server first ran with this, never earlier."""
        since = self.store.meta('risk_calls_from')
        if since is None:
            since = self.clock().astimezone(dt.timezone.utc).date().isoformat()
            self.store.set_meta('risk_calls_from', since)
        s = self.settings
        return RC.RiskCalls(dt.date.fromisoformat(since), s.max_floor_drawdown, s.max_gross_leverage)

    def _btc_close(self) -> tuple[dt.date, float] | None:
        """BTC's last stored daily close, which the live estimate of a hedge starts from."""
        x = self.store.meta('btc_close')
        return (dt.date.fromisoformat(x.split()[0]), float(x.split()[1])) if x else None

    def sync_btc_close(self) -> None:
        """Read BTC's latest daily close from the archive while a trader holds a hedge. May use the network."""
        book = self.book()
        days = [fl.dates[-1] for fl in book.floors.values() if fl.dates and book.hedge_usd(fl.id) > 0]
        if not days or (book.btc_close and book.btc_close[0] >= max(days)):
            return
        from .lab.forward import _spot
        end, st = max(days) + dt.timedelta(days=1), self.settings
        bars = _spot(RC.SYMBOL, dict(root=st.data_dir, market=st.market, end=end.isoformat(),
                                     history_start=(end - dt.timedelta(days=7)).isoformat(),
                                     max_bytes=int(st.cache_max_gb * 10 ** 9)))
        if bars is None or not len(bars.data):
            log.warning('hedge: BTC\'s close on %s is not in the archive, so its live value is not shown', max(days))
            return
        day = dt.datetime.fromtimestamp(bars.data[-1, 0] / 1000, dt.timezone.utc).date()
        self.store.set_meta('btc_close', f'{day} {float(bars.data[-1, 4])!r}')

    def _begun(self) -> dict | None:
        """The owner's latest fresh start (ceo/fresh_start.py), or None while the fund runs from its first day."""
        form = getattr(self.ctx, 'form', None)
        return form.begun if form is not None else None

    def book(self) -> B.Book:
        # The CEO service asks for the book while holding its own lock, so ask it for the policy
        # before taking ours: one lock order (CEO, then fund) and no deadlock between request threads.
        ceo = getattr(self.ctx, 'ceo', None)
        policy = ceo.policy() if ceo is not None else None
        with self._lock:
            if self._store is None or not self.store.strategies('seed'):
                self.sync()
            src, risk, btc = self.ctx.source, self._risk(), self._btc_close()
            s, begun = self.settings, self._begun()
            start = begun['start'] if begun else None
            key = (s.fund, start, self.store.version, src.data_as_of(),
                   tuple((t.id, len(t.equity), t.equity[-1][1] if t.equity else None) for t in self.ctx.trials()),
                   policy.key if policy else None, risk, btc)
            if self._book is None or key != self._book_key:
                self._book = B.build_book(self._records(), s.fund, s.max_trial_drawdown,
                                          policy if policy else None, risk, btc, start=start)
                self._book_key = key
            return self._book

    # -- what the API serves

    def lab_pulse(self) -> dict:
        lab = self.ctx.lab
        if lab is None:
            return dict(enabled=False)
        rooms = lab.overview().get('rooms') or []
        states = lambda k: sum(int((r.get('states') or {}).get(k, 0)) for r in rooms)  # noqa: E731
        pool = self.ctx.pool
        workers = int(pool.stats().get('workers', 0)) if pool is not None else 0
        since = self.clock() - dt.timedelta(days=7)
        new = sum(1 for s in self.store.strategies('lab') if (_parse_ts(s['created_at']) or since) >= since)
        return dict(enabled=True, agents=sum(int(r.get('agents', 0)) for r in rooms), searching=states('searching'),
                    evaluating=states('evaluating'), graduated=states('graduated'),
                    trials=sum(int(r.get('trials', 0)) for r in rooms), workers=workers, discovered_7d=new)

    def fund(self) -> dict:
        book = self.book()
        judge = self.settings.fund.judge_days
        return dict(book.fund(), lab=self.lab_pulse(), tuning=self.tuning()['settings'], judge_days=judge,
                    briefing=briefing(book, judge, self._floor_risks()))

    def floors(self) -> list[dict]:
        return self.book().floors_list()

    def floor(self, fid: str) -> dict | None:
        return self.book().floor(fid)

    def _floor_risks(self) -> dict[str, dict]:
        risks = {fid: self.floor_risk(fid) for fid in B.FLOORS}
        return {fid: r for fid, r in risks.items() if r is not None}

    def floor_risk(self, fid: str) -> dict | None:
        desk = getattr(self.ctx, 'desk', None)
        return self.book().floor_risk(fid, self._risk_limits(fid), desk.holding if desk is not None else None)

    def risk_calls(self, fid: str) -> dict | None:
        return self.book().risk_calls(fid)

    def _risk_limits(self, fid: str) -> dict:
        """The [risk] limits for one floor, tightened by the directives in force now."""
        s = self.settings
        out = dict(leverage=s.max_gross_leverage, floor_drawdown=s.max_floor_drawdown,
                   strategy_drawdown=s.max_trial_drawdown)
        ceo = getattr(self.ctx, 'ceo', None)
        p = ceo.policy() if ceo is not None else None
        if p:
            now = self.clock()
            out['leverage'] = p.leverage_limit(fid, now, out['leverage'])
            for k in ('floor_drawdown', 'strategy_drawdown'):
                out[k] = p.drawdown_limit(fid, None, now.date(), out[k])
        return out

    def leaderboard(self, floor: str | None = None, status: str | None = None, ranked: bool | None = None,
                    limit: int = 100, offset: int = 0) -> dict:
        return self.book().leaderboard(floor, status, ranked=ranked, limit=limit, offset=offset)

    def strategy(self, sid: str) -> dict | None:
        return self.book().strategy(sid)

    def trader(self, tid: str) -> dict | None:
        return self.book().trader(tid)

    # -- tuning the gate (Amendment 2, rule 4)

    def _bounds(self, name: str) -> tuple[float, float]:
        f = self.settings.fund
        return getattr(f, f'{name}_lo'), getattr(f, f'{name}_hi')

    def current(self, name: str) -> float:
        tuned = self.store.tuned().get(name)
        if tuned is not None:
            return float(tuned['value'])
        return float(getattr(self.settings.lab, name))

    def tuning(self) -> dict:
        tuned = self.store.tuned()
        out = []
        for name, by in (('min_validation_sharpe', 'room_manager'), ('gate_min_sharpe', 'floor_supervisor')):
            lo, hi = self._bounds(name)
            t = tuned.get(name)
            out.append(dict(name=name, label=LABELS[name], value=self.current(name), lo=lo, hi=hi,
                            set_by=t['set_by'] if t else 'config', changed_at=_parse_ts(t['changed_at']) if t else None,
                            reason=t['reason'] if t else None))
        trades = float(self.settings.lab.gate_min_trades)
        out.append(dict(name='gate_min_trades', label=LABELS['gate_min_trades'], value=trades, lo=trades, hi=trades,
                        set_by='config', changed_at=None, reason='Fixed in the .ini: the bots never move it.'))
        return dict(settings=out, history=self.store.history())

    def _apply_tuning(self) -> None:
        """Make the lab and its gate use the tuned values."""
        lab = self.ctx.lab
        if lab is None:
            return
        tuned = self.store.tuned()
        if 'min_validation_sharpe' in tuned:
            lab.min_validation_sharpe = float(tuned['min_validation_sharpe']['value'])
        if 'gate_min_sharpe' in tuned:
            lab.gate.min_sharpe = float(tuned['gate_min_sharpe']['value'])

    def _set(self, name: str, new: float, by: str, reason: str, now: dt.datetime) -> bool:
        lo, hi = self._bounds(name)
        old = self.current(name)
        new = round(min(hi, max(lo, new)), 4)
        if abs(new - old) < 1e-9:
            return False
        self.store.change(name, old, new, by, reason, now)
        log.info('gate tuning: %s %s -> %s by %s: %s', name, old, new, by, reason)
        self._apply_tuning()
        return True

    def tune_rooms(self, now: dt.datetime) -> bool:
        """The room manager: keep test-window scores near [tuning] tests_per_room_per_day per room."""
        lab = self.ctx.lab
        rooms = lab.rooms()
        if not rooms:
            return False
        since = now - dt.timedelta(days=1)
        tests = sum(1 for r in rooms for g in lab.gate.results(room_id=r['id'])
                    if (_parse_ts(g['created_at']) or since) >= since)
        per_room = tests / len(rooms)
        budget = self.settings.fund.tests_per_room_per_day
        step, v = self.settings.fund.tuning_step, self.current('min_validation_sharpe')
        if per_room > budget:
            return self._set('min_validation_sharpe', v + step, 'room_manager',
                             f'Rooms scored {per_room:.1f} candidates each on the test window in the last day, over the '
                             f'budget of {budget}: a higher validation bar spends fewer test-window scores.', now)
        if per_room < budget / 2:
            return self._set('min_validation_sharpe', v - step, 'room_manager',
                             f'Rooms scored {per_room:.1f} candidates each on the test window in the last day, under '
                             f'half the budget of {budget}: a lower validation bar sends more to the test window '
                             '(each one still counts as a trial).', now)
        return False

    def tune_gate(self, now: dt.datetime) -> bool:
        """The floor supervisors: a higher gate when graduates do badly forward, a lower one in a drought."""
        fs = self.settings.fund
        book = self.book()
        sharpes = [x['forward']['sharpe'] for x in book.strategies()
                   if x['source'] == 'lab' and x['forward']['days'] >= fs.min_days and x['forward']['sharpe'] is not None]
        v = self.current('gate_min_sharpe')
        if sharpes and statistics.median(sharpes) < 0:
            return self._set('gate_min_sharpe', v + fs.tuning_step, 'floor_supervisor',
                             f'The median forward Sharpe of the {len(sharpes)} graduates with {fs.min_days} forward days is '
                             f'{statistics.median(sharpes):.2f}, below 0: a stricter gate.'.replace('-', '\u2212'), now)
        marks = [_parse_ts(s['created_at']) for s in self.store.strategies('lab')]
        t = self.store.tuned().get('gate_min_sharpe')
        if t and t['changed_at']:
            marks.append(_parse_ts(t['changed_at']))
        since = self.store.meta('tuning_since')
        if since is None:
            self.store.set_meta('tuning_since', now.isoformat())
            since = now.isoformat()
        marks.append(_parse_ts(since))
        last = max(m for m in marks if m is not None)
        if (now - last) >= dt.timedelta(days=fs.drought_days):
            return self._set('gate_min_sharpe', v - fs.tuning_step, 'floor_supervisor',
                             f'Nothing has graduated for {(now - last).days} days: a looser gate, inside its bounds.', now)
        return False

    def maybe_tune(self, now: dt.datetime) -> None:
        """Once a UTC day, while the lab is training."""
        lab = self.ctx.lab
        if lab is None or getattr(lab, 'pool', None) is None:
            return
        day = now.astimezone(dt.timezone.utc).date().isoformat()
        if self.store.meta('tuned_on') == day:
            return
        self.tune_rooms(now)
        self.tune_gate(now)
        self.store.set_meta('tuned_on', day)

    # -- the event log (issue #10): what the pool decided, written once

    def pending_events(self) -> list[dict]:
        """Pool decisions not yet in the event log, oldest first: graduates joining, strategies ranking,
        going on probation or retiring, traders rebalancing, supervisors re-splitting capital and the bots
        tuning the gate. On the first call, from [fund] events_backfill_days before the latest complete day (the
        data's date, not the clock's, so the same data always gives the same log); then everything new."""
        now = self.clock()
        book = self.book()
        start = self.store.meta('announce_from')
        if start is None:
            days = [fl.dates[-1] for fl in book.floors.values() if fl.dates]
            back = dt.timedelta(days=self.settings.fund.events_backfill_days)
            anchor = (dt.datetime.combine(max(days) + dt.timedelta(days=1), dt.time(), dt.timezone.utc)
                      if days else now)
            start = (anchor - back).isoformat()
            self.store.set_meta('announce_from', start)
        since = _parse_ts(start)
        begun = self._begun()
        items = []
        for h in book.happenings():
            ts = dt.datetime.combine(h['date'] + dt.timedelta(days=1), dt.time(), dt.timezone.utc)
            key = h['key']
            if begun and h['kind'] in MONEY_KINDS:
                # A new fund decides again on days the one before it already logged. What it would have done
                # before it was started is on its pages, not in the log.
                if begun['as_of'] is not None and h['date'] < begun['as_of']:
                    continue
                key = f'fund{begun["id"]}:{key}'
            items.append(dict(key=key, kind=h['kind'], ts=ts, message=h['message']))
        for st in self.store.strategies('lab'):
            bt = st['backtest'] or {}
            sh = bt.get('sharpe')
            ev = [f'test Sharpe {sh:.2f}' if sh is not None else None,
                  f"{bt['trades']} test trades" if bt.get('trades') is not None else None,
                  f"deflated Sharpe {bt['deflated_sharpe']:.2f}" if bt.get('deflated_sharpe') is not None else None,
                  f"after {bt['n_trials']:,} trials" if bt.get('n_trials') is not None else None]
            evidence = ', '.join(x for x in ev if x)
            items.append(dict(key=f"joined:{st['id']}", kind='strategy_joined', ts=_parse_ts(st['created_at']),
                              message=f"{st['name']} passed the gate and joins the {B.FLOOR_NAMES.get(st['floor'], st['floor'])} "
                                      f"pool, warming up until it has forward days" + (f' ({evidence})' if evidence else '')
                                      + '.'))
        for t in self.store.tuning_log():
            who = t['by'].replace('_', ' ')
            items.append(dict(key=f"tuned:{t['id']}", kind='gate_tuned', ts=_parse_ts(t['ts']),
                              message=f"The {who} moved {LABELS.get(t['name'], t['name']).lower()} from "
                                      f"{t['old']:.2f} to {t['new']:.2f}. {t['reason']}"))
        done = self.store.announced()
        out = [i for i in items if i['key'] not in done and i['ts'] is not None and since < i['ts'] <= now]
        return sorted(out, key=lambda i: (i['ts'], i['key']))

    def announce(self, items: list[dict] | None = None) -> list:
        """Write pending pool decisions to the event log and the stream. Call on the event loop (the hub's
        counter is the loop's), with `items` from pending_events computed in a thread if it may be slow."""
        from .models import Event
        items = self.pending_events() if items is None else items
        done = self.store.announced()
        hub, src = self.ctx.hub, self.ctx.source
        out = []
        for i in items:
            if i['key'] in done:
                continue
            e = Event(seq=hub.next_seq(), ts=i['ts'], kind=i['kind'], trial_id=None, message=i['message'])
            try:
                if hasattr(src, 'transaction'):
                    with src.transaction():
                        src.add_event(e)
                else:
                    src.add_event(e)
            except Exception:  # noqa: BLE001 - an event that can't be stored is still broadcast and logged
                log.exception('strategy pool: could not store an event')
            hub.publish('event', e, seq=e.seq)
            self.store.mark_announced([i['key']], self.clock())
            out.append(e)
        return out

    # -- the background task

    async def run(self, ctx: Any = None) -> None:
        """Sync, replay what is due and tune, at startup and every [strategies] check_seconds."""
        while True:
            try:
                await asyncio.to_thread(self.sync)
                await self.replay(await asyncio.to_thread(self.due))
                await asyncio.to_thread(self.maybe_tune, self.clock())
                await asyncio.to_thread(self.sync_btc_close)
                self.announce(await asyncio.to_thread(self.pending_events))
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep the pool running; the error is logged
                log.exception('strategy pool: update failed')
            await asyncio.sleep(self.settings.fund.check_seconds)


async def run_fund(ctx: Any) -> None:
    """Background task for create_app: keep the strategy pool, its forward curves and the gate tuning current."""
    await ctx.fund.run(ctx)
