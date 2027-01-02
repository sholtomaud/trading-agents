"""Server settings, read from an .ini file with the standard library's configparser."""
from __future__ import annotations

import configparser
import dataclasses
import datetime as dt
import math
import os
import re
from dataclasses import dataclass, field

DATA_MODES = ('stub', 'store')
MARKETS = ('archive', 'fixtures')
FEEDS = ('binance', 'fake', 'none')
DESK_MODES = ('auto', 'true', 'false')

SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(SERVER_DIR)

DEFAULTS = {
    'server': {'host': '127.0.0.1', 'port': '8000', 'static_dir': '', 'heartbeat_seconds': '15'},
    'data': {'dir': '../var', 'runs_dir': '../fixtures/golden', 'mode': 'stub', 'market': 'archive',
             'refresh_seconds': '3600', 'cutoff': '', 'universe_size': '50', 'cache_max_gb': '20'},
    'feed': {'kind': 'none', 'ticker_symbols': ', '.join(
        s + 'USDT' for s in ('BTC', 'ETH', 'SOL', 'BNB', 'XRP', 'DOGE', 'ADA', 'AVAX', 'LINK', 'TRX', 'TON', 'DOT'))},
    'desk': {'enabled': 'auto'},
    'markets': {'enabled': 'auto'},
    'dev': {'market_controls': 'false'},
    'risk': {'max_gross_leverage': '3.0', 'max_trial_drawdown': '0.2', 'max_floor_drawdown': '0.1'},
    'compute': {'enabled': 'false', 'max_workers': '0', 'min_cpu_headroom': '0.25', 'min_mem_headroom': '0.2',
                'quiet_hours': '', 'quiet_max_workers': '0', 'pause_on_battery': 'true', 'max_attempts': '3',
                'db': ''},
    'lab': {'enabled': 'false', 'rooms': '3', 'explorer_rooms': '1', 'minute_rooms': '1', 'agents_per_room': '120', 'seed': '0',
            'room_families': 'velez_gate, trend; mean_reversion, breakout; carry', 'symbols': '',
            'symbols_per_room': '10', 'train_start': '2023-01-01', 'validation_start': '2025-01-01',
            'test_start': '2025-10-01', 'test_end': '2026-12-01', 'history_days': '300', 'children': '4',
            'generation_seconds': '120', 'cull_after': '25', 'novelty_weight': '0.25', 'archive_bins': '4',
            'min_validation_sharpe': '1.0', 'min_validation_trades': '10', 'gate_min_sharpe': '1.0',
            'gate_min_trades': '30', 'gate_max_luck': '0.1', 'tick_seconds': '2', 'family_selection': 'round_robin',
            'family_explore': '0.2', 'family_temperature': '0.5',
            'family_evidence': 'median', 'complexity_cost': '0.02', 'validation_folds': '1',
            'validation_aggregate': 'min', 'min_validation_dsr': '0'},
    'fund': {'directional_capital': '10000', 'market_neutral_capital': '10000', 'traders_per_floor': '5',
             'supervisor_every_days': '7', 'min_trader_share': '0.05', 'db': '', 'events_backfill_days': '7',
             'judge_days': '90'},
    'strategies': {'min_days': '14', 'trail_days': '30', 'probations_to_retire': '3', 'check_seconds': '600'},
    'tuning': {'min_validation_sharpe_lo': '0.5', 'min_validation_sharpe_hi': '2.0', 'gate_min_sharpe_lo': '1.0',
               'gate_min_sharpe_hi': '2.0', 'tests_per_room_per_day': '5', 'drought_days': '14', 'step': '0.1'},
    'costs': {'currency': 'USD', 'hosting_monthly': '0', 'salary_monthly': '0', 'tokens_monthly_budget': '0',
              'compute_monthly': '0', 'other_monthly': '0', 'tax_provision_rate': '0'},
    'ceo': {'db': '', 'p_close_12m_warn': '0.2', 'p_close_12m_critical': '0.5', 'runway_warn_months': '6',
            'runway_critical_months': '3', 'negative_cash_flow_months': '2', 'drawdown_warn': '0.5',
            'drawdown_critical': '0.8', 'benchmark_days': '90', 'default_reserve_months': '6',
            'close_reserve_months': '1', 'horizon_months': '24', 'paths': '2000', 'seed': '0', 'prior_days': '30',
            'prior_vol_annual': '0.6', 'prior_edge_annual': '0.5', 'innovation_df': '4', 'token_cost_uncertainty': '0.5',
            'check_seconds': '600'},
    'sims': {'enabled': 'true', 'db': '', 'max_workers': '0', 'history_start': '2020-10-01', 'history_end': '2026-12-01',
             'agents_per_room': '120', 'generations': '40',
             'symbols': 'BTCUSDT, ETHUSDT, SOLUSDT, BNBUSDT, XRPUSDT, DOGEUSDT, ADAUSDT, AVAXUSDT, LINKUSDT'},
    'pay': {'goal_after_tax': '100000', 'currency': 'AUD', 'usd_rate': '0.65', 'levy': '0.02',
            'tax_brackets': '0: 0, 18200: 0.15, 45000: 0.30, 135000: 0.37, 190000: 0.45'},
    'assistant': {'enabled': 'false', 'model': 'claude-opus-5-5', 'effort': 'low', 'max_iterations': '8',
                  'max_tokens': '16000', 'price_input_per_mtok': '4', 'price_output_per_mtok': '20',
                  'price_cache_read_per_mtok': '0.2', 'price_cache_write_per_mtok': '5'},
}


@dataclass(frozen=True)
class ComputeSettings:
    """[compute]: the lab's adaptive job pool (server/trading_agents/lab/jobs.py)."""
    enabled: bool = False
    max_workers: int = 0                  # 0: CPUs (cgroup quota if lower) minus one
    min_cpu_headroom: float = 0.25        # add workers only while this share of CPU stays free
    min_mem_headroom: float = 0.2         # ... and this share of memory
    quiet_hours: tuple[dt.time, dt.time] | None = None  # local time; may wrap past midnight
    quiet_max_workers: int = 0
    pause_on_battery: bool = True
    max_attempts: int = 3                 # a job whose worker dies is retried until this many attempts
    db: str = ''                          # empty: <data dir>/lab.sqlite3


def parse_quiet_hours(text: str) -> tuple[dt.time, dt.time] | None:
    """'' -> None; 'HH:MM-HH:MM' -> (start, end)."""
    text = text.strip()
    if not text:
        return None
    try:
        a, b = text.split('-')
        start, end = (dt.time.fromisoformat(x.strip()) for x in (a, b))
        if len(a.strip()) != 5 or len(b.strip()) != 5:
            raise ValueError
    except ValueError:
        raise ValueError(f'[compute] quiet_hours = {text!r}: expected HH:MM-HH:MM, or empty') from None
    return start, end


def _compute(cp: configparser.ConfigParser, resolve) -> ComputeSettings:
    sec = 'compute'
    c = ComputeSettings(
        enabled=cp.getboolean(sec, 'enabled'),
        max_workers=cp.getint(sec, 'max_workers'),
        min_cpu_headroom=cp.getfloat(sec, 'min_cpu_headroom'),
        min_mem_headroom=cp.getfloat(sec, 'min_mem_headroom'),
        quiet_hours=parse_quiet_hours(cp.get(sec, 'quiet_hours')),
        quiet_max_workers=cp.getint(sec, 'quiet_max_workers'),
        pause_on_battery=cp.getboolean(sec, 'pause_on_battery'),
        max_attempts=cp.getint(sec, 'max_attempts'),
        db=resolve(cp.get(sec, 'db').strip()) if cp.get(sec, 'db').strip() else '',
    )
    for name in ('min_cpu_headroom', 'min_mem_headroom'):
        v = getattr(c, name)
        if not 0 <= v < 1:
            raise ValueError(f'[compute] {name} = {v}: expected a fraction from 0 up to 1')
    for name in ('max_workers', 'quiet_max_workers'):
        if getattr(c, name) < 0:
            raise ValueError(f'[compute] {name} = {getattr(c, name)}: expected 0 or more')
    if c.max_attempts < 1:
        raise ValueError(f'[compute] max_attempts = {c.max_attempts}: expected 1 or more')
    return c


FAMILIES = ('velez_gate', 'trend', 'carry', 'mean_reversion', 'breakout', 'neuro', 'explorer')
MINUTE_FAMILIES = ('minute_reversal', 'minute_breakout', 'lead_lag')     # decide on 1 to 30 minute bars
FAMILIES += MINUTE_FAMILIES
FAMILY_SELECTION = ('round_robin', 'adaptive')
FAMILY_EVIDENCE = ('median', 'best')
VALIDATION_AGGREGATES = ('min', 'median', 'mean')
AUTHORED_DIR = os.path.join(SERVER_DIR, 'trading_agents', 'lab', 'methods', 'authored')


def known_families() -> tuple[str, ...]:
    """The built-in families and those the strategy author wrote (lab/methods/authored/, one module per family,
    named after it), read from the directory so config does not import the lab."""
    extra = sorted(f[:-3] for f in os.listdir(AUTHORED_DIR) if f.endswith('.py') and not f.startswith('_')) \
        if os.path.isdir(AUTHORED_DIR) else []
    return FAMILIES + tuple(x for x in extra if x not in FAMILIES)


_SYMBOL = re.compile(r'^[A-Z0-9]{2,30}$')
_MODEL = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._:@\-]{0,99}$')


@dataclass(frozen=True)
class LabSettings:
    """[lab]: rooms of learning agents (docs/rooms-plan.md, work packages 11 and 12).

    The train, validation and test windows are half-open and follow each other:
    [train_start, validation_start), [validation_start, test_start), [test_start, test_end).
    The defaults end before the frozen candidates' forward trials start (2026-12-02), so nothing
    the lab fits or scores looks into the forward period. Data is loaded from `history_days`
    before train_start, for indicators to warm up; trading starts at each window's start."""
    enabled: bool = False
    rooms: int = 3
    agents_per_room: int = 120
    seed: int = 0
    room_families: tuple[tuple[str, ...], ...] = (('velez_gate', 'trend'), ('mean_reversion', 'breakout'), ('carry',))
    explorer_rooms: int = 0                # and rooms of explorers, which find their own style (the .ini default is 1)
    minute_rooms: int = 0                  # rooms on top of `rooms` that search MINUTE_FAMILIES (the .ini default is 1)
    symbols: tuple[str, ...] = ()          # empty: the cache's universe ([data] universe_size)
    symbols_per_room: int = 10
    train_start: dt.date = dt.date(2023, 1, 1)
    validation_start: dt.date = dt.date(2025, 1, 1)
    test_start: dt.date = dt.date(2025, 10, 1)
    test_end: dt.date = dt.date(2026, 12, 1)
    history_days: int = 300
    children: int = 4                      # lambda of the (1 + lambda) search: candidates per generation
    generation_seconds: float = 120.0      # at least this long between two generations of one agent
    cull_after: int = 25                   # generations without a better validation score before retiring
    novelty_weight: float = 0.25           # fitness bonus for a candidate in an empty cell of the room's archive
    archive_bins: int = 4                  # bins per behaviour axis of the diversity archive
    min_validation_sharpe: float = 1.0     # a candidate goes to the test window only from here
    min_validation_trades: int = 10
    gate_min_sharpe: float = 1.0           # velez-agent's gate, on the test window after full costs
    gate_min_trades: int = 30
    gate_max_luck: float = 0.0             # the most luck may explain of a final test, after all of them (the .ini default is 0.1)
    tick_seconds: float = 2.0
    # How a room picks the family of a new agent: in turn, or weighted by how each family's agents
    # have done on validation (lab/evolve.py), so the room's mix of architectures evolves.
    family_selection: str = 'round_robin'
    family_explore: float = 0.2            # adaptive: share of draws spread evenly over the allowed families
    family_temperature: float = 0.5        # adaptive: softmax temperature on the families' scores
    family_evidence: str = 'median'        # adaptive: an agent's median validation over its generations, or its best
    complexity_cost: float = 0.02          # selection fitness lost per unit of Method.size (neuro: nodes + links)
    # Robust selection: the validation window in this many consecutive folds, a candidate's validation
    # score being the folds' aggregate (min: it must hold up in every part of the period). 1: one window.
    validation_folds: int = 1
    validation_aggregate: str = 'min'
    # Send a candidate to the test window only when the deflated Sharpe ratio of its validation equity,
    # charged for every trial the room had run, is at least this (a probability; 0: no bar).
    min_validation_dsr: float = 0.0

    @property
    def history_start(self) -> dt.date:
        return self.train_start - dt.timedelta(days=self.history_days)

    def windows(self):
        from .lab.types import Window
        return [Window('train', self.train_start, self.validation_start),
                Window('validation', self.validation_start, self.test_start),
                Window('test', self.test_start, self.test_end)]

    def validation_windows(self):
        """The validation folds, consecutive and covering [validation_start, test_start); [] with one fold."""
        from .lab.types import Window
        n = self.validation_folds
        if n <= 1:
            return []
        days = (self.test_start - self.validation_start).days
        cuts = [self.validation_start + dt.timedelta(days=round(days * k / n)) for k in range(n + 1)]
        return [Window(f'validation-{k + 1}', cuts[k], cuts[k + 1]) for k in range(n)]

    def families_of(self, room_index: int) -> tuple[str, ...]:
        return self.room_families[room_index % len(self.room_families)]


def _lab(cp: configparser.ConfigParser) -> LabSettings:
    sec = 'lab'

    def day(key):
        try:
            return dt.date.fromisoformat(cp.get(sec, key).strip())
        except ValueError:
            raise ValueError(f'[lab] {key}: expected YYYY-MM-DD') from None

    rooms = tuple(tuple(f.strip() for f in part.split(',') if f.strip())
                  for part in cp.get(sec, 'room_families').split(';') if part.strip())
    if not rooms or any(not r for r in rooms):
        raise ValueError('[lab] room_families: expected families per room, e.g. "velez_gate, trend; carry"')
    for r in rooms:
        for f in r:
            if f not in known_families():
                raise ValueError(f'[lab] room_families: unknown family {f!r}; known: {", ".join(known_families())}')
    symbols = tuple(x.strip() for x in cp.get(sec, 'symbols').split(',') if x.strip())
    for x in symbols:
        if not _SYMBOL.match(x):
            raise ValueError(f'[lab] symbols: {x!r} is not a symbol such as BTCUSDT')
    lab = LabSettings(
        enabled=cp.getboolean(sec, 'enabled'),
        rooms=cp.getint(sec, 'rooms'),
        minute_rooms=cp.getint(sec, 'minute_rooms'),
        explorer_rooms=cp.getint(sec, 'explorer_rooms'),
        agents_per_room=cp.getint(sec, 'agents_per_room'),
        seed=cp.getint(sec, 'seed'),
        room_families=rooms,
        symbols=symbols,
        symbols_per_room=cp.getint(sec, 'symbols_per_room'),
        train_start=day('train_start'),
        validation_start=day('validation_start'),
        test_start=day('test_start'),
        test_end=day('test_end'),
        history_days=cp.getint(sec, 'history_days'),
        children=cp.getint(sec, 'children'),
        generation_seconds=cp.getfloat(sec, 'generation_seconds'),
        cull_after=cp.getint(sec, 'cull_after'),
        novelty_weight=cp.getfloat(sec, 'novelty_weight'),
        archive_bins=cp.getint(sec, 'archive_bins'),
        min_validation_sharpe=cp.getfloat(sec, 'min_validation_sharpe'),
        min_validation_trades=cp.getint(sec, 'min_validation_trades'),
        gate_min_sharpe=cp.getfloat(sec, 'gate_min_sharpe'),
        gate_min_trades=cp.getint(sec, 'gate_min_trades'),
        gate_max_luck=cp.getfloat(sec, 'gate_max_luck'),
        tick_seconds=cp.getfloat(sec, 'tick_seconds'),
        family_selection=cp.get(sec, 'family_selection').strip(),
        family_explore=cp.getfloat(sec, 'family_explore'),
        family_temperature=cp.getfloat(sec, 'family_temperature'),
        family_evidence=cp.get(sec, 'family_evidence').strip(),
        complexity_cost=cp.getfloat(sec, 'complexity_cost'),
        validation_folds=cp.getint(sec, 'validation_folds'),
        validation_aggregate=cp.get(sec, 'validation_aggregate').strip(),
        min_validation_dsr=cp.getfloat(sec, 'min_validation_dsr'),
    )
    if lab.family_evidence not in FAMILY_EVIDENCE:
        raise ValueError(f'[lab] family_evidence = {lab.family_evidence}: expected one of {", ".join(FAMILY_EVIDENCE)}')
    if lab.complexity_cost < 0:
        raise ValueError(f'[lab] complexity_cost = {lab.complexity_cost}: expected 0 or more')
    if lab.family_selection not in FAMILY_SELECTION:
        raise ValueError(f'[lab] family_selection = {lab.family_selection}: expected one of {", ".join(FAMILY_SELECTION)}')
    if not 0.0 <= lab.family_explore <= 1.0:
        raise ValueError(f'[lab] family_explore = {lab.family_explore}: expected 0 to 1')
    if not lab.family_temperature > 0:
        raise ValueError(f'[lab] family_temperature = {lab.family_temperature}: expected more than 0')
    if lab.validation_folds < 1:
        raise ValueError(f'[lab] validation_folds = {lab.validation_folds}: expected 1 or more')
    if lab.validation_aggregate not in VALIDATION_AGGREGATES:
        raise ValueError(f'[lab] validation_aggregate = {lab.validation_aggregate}: expected one of '
                         f'{", ".join(VALIDATION_AGGREGATES)}')
    if not 0.0 <= lab.min_validation_dsr < 1.0:
        raise ValueError(f'[lab] min_validation_dsr = {lab.min_validation_dsr}: expected 0 up to (not including) 1')
    if not 0.0 <= lab.gate_max_luck < 1.0:
        raise ValueError(f'[lab] gate_max_luck = {lab.gate_max_luck}: expected 0 up to (not including) 1')
    for name in ('rooms', 'agents_per_room', 'symbols_per_room', 'children', 'cull_after'):
        if getattr(lab, name) < 1:
            raise ValueError(f'[lab] {name} = {getattr(lab, name)}: expected 1 or more')
    for name in ('minute_rooms', 'explorer_rooms', 'history_days', 'min_validation_trades', 'gate_min_trades'):
        if getattr(lab, name) < 0:
            raise ValueError(f'[lab] {name} = {getattr(lab, name)}: expected 0 or more')
    for name in ('generation_seconds', 'novelty_weight'):
        if getattr(lab, name) < 0:
            raise ValueError(f'[lab] {name} = {getattr(lab, name)}: expected 0 or more')
    if lab.archive_bins < 2:
        raise ValueError(f'[lab] archive_bins = {lab.archive_bins}: expected 2 or more')
    if not lab.tick_seconds > 0:
        raise ValueError(f'[lab] tick_seconds = {lab.tick_seconds}: expected more than 0')
    if not lab.train_start < lab.validation_start < lab.test_start < lab.test_end:
        raise ValueError('[lab] windows: expected train_start < validation_start < test_start < test_end')
    if lab.validation_folds > 1 and (lab.test_start - lab.validation_start).days < 7 * lab.validation_folds:
        raise ValueError(f'[lab] validation_folds = {lab.validation_folds}: each fold needs at least 7 days of the '
                         'validation window')
    return lab


@dataclass(frozen=True)
class FundSettings:
    """[fund], [strategies] and [tuning]: the shared strategy pool, its traders, floors and the fund, and the
    hard bounds inside which the bots tune the gate (docs/rooms-plan.md, Amendment 2)."""
    directional_capital: float = 10000.0   # [fund]: paper capital of each floor
    market_neutral_capital: float = 10000.0
    traders_per_floor: int = 5             # one per style: top1, top3, inverse_vol, momentum, diversifier
    supervisor_every_days: int = 7         # the floor supervisor re-splits capital this often
    min_trader_share: float = 0.05         # ... giving each trader at least this share
    db: str = ''                           # empty: <data dir>/fund.sqlite3
    events_backfill_days: int = 7          # on first start, log the pool's decisions from this many days back
    judge_days: int = 90                   # forward days before the fund's own Sharpe is shown as meaningful
    min_days: int = 14                     # [strategies]: forward days before a strategy is ranked
    trail_days: int = 30                   # probation after trailing buy-and-hold this many days running
    probations_to_retire: int = 3
    check_seconds: float = 600.0           # how often the pool looks for graduates and a new complete day
    min_validation_sharpe_lo: float = 0.5  # [tuning]: hard bounds the room managers stay inside
    min_validation_sharpe_hi: float = 2.0
    gate_min_sharpe_lo: float = 1.0        # ... and the floor supervisors
    gate_min_sharpe_hi: float = 2.0
    tests_per_room_per_day: int = 5        # the room managers' test-window budget
    drought_days: int = 14                 # lower the gate after this many days without a graduate
    tuning_step: float = 0.1

    def capital(self, floor: str) -> float:
        return self.directional_capital if floor == 'directional' else self.market_neutral_capital


def _fund(cp: configparser.ConfigParser, resolve, lab: LabSettings) -> FundSettings:
    db = cp.get('fund', 'db').strip()
    f = FundSettings(
        directional_capital=cp.getfloat('fund', 'directional_capital'),
        market_neutral_capital=cp.getfloat('fund', 'market_neutral_capital'),
        traders_per_floor=cp.getint('fund', 'traders_per_floor'),
        supervisor_every_days=cp.getint('fund', 'supervisor_every_days'),
        min_trader_share=cp.getfloat('fund', 'min_trader_share'),
        db=resolve(db) if db else '',
        events_backfill_days=cp.getint('fund', 'events_backfill_days'),
        judge_days=cp.getint('fund', 'judge_days'),
        min_days=cp.getint('strategies', 'min_days'),
        trail_days=cp.getint('strategies', 'trail_days'),
        probations_to_retire=cp.getint('strategies', 'probations_to_retire'),
        check_seconds=cp.getfloat('strategies', 'check_seconds'),
        min_validation_sharpe_lo=cp.getfloat('tuning', 'min_validation_sharpe_lo'),
        min_validation_sharpe_hi=cp.getfloat('tuning', 'min_validation_sharpe_hi'),
        gate_min_sharpe_lo=cp.getfloat('tuning', 'gate_min_sharpe_lo'),
        gate_min_sharpe_hi=cp.getfloat('tuning', 'gate_min_sharpe_hi'),
        tests_per_room_per_day=cp.getint('tuning', 'tests_per_room_per_day'),
        drought_days=cp.getint('tuning', 'drought_days'),
        tuning_step=cp.getfloat('tuning', 'step'),
    )
    for name in ('directional_capital', 'market_neutral_capital', 'check_seconds', 'tuning_step'):
        if not getattr(f, name) > 0:
            raise ValueError(f'{name} = {getattr(f, name)}: expected more than 0')
    for name in ('traders_per_floor', 'supervisor_every_days', 'probations_to_retire', 'trail_days',
                 'tests_per_room_per_day', 'drought_days'):
        if getattr(f, name) < 1:
            raise ValueError(f'{name} = {getattr(f, name)}: expected 1 or more')
    if f.events_backfill_days < 0:
        raise ValueError(f'[fund] events_backfill_days = {f.events_backfill_days}: expected 0 or more')
    if f.judge_days < 2:
        raise ValueError(f'[fund] judge_days = {f.judge_days}: expected 2 or more')
    if f.min_days < 2:
        raise ValueError(f'[strategies] min_days = {f.min_days}: expected 2 or more (a Sharpe needs returns)')
    if not 0 <= f.min_trader_share * f.traders_per_floor <= 1:
        raise ValueError(f'[fund] min_trader_share = {f.min_trader_share}: the traders\' minimum shares add up '
                         'to more than the whole floor')
    for name, value in (('min_validation_sharpe', lab.min_validation_sharpe), ('gate_min_sharpe', lab.gate_min_sharpe)):
        lo, hi = getattr(f, f'{name}_lo'), getattr(f, f'{name}_hi')
        if not lo <= hi:
            raise ValueError(f'[tuning] {name}_lo = {lo} is above {name}_hi = {hi}')
        if not lo <= value <= hi:
            raise ValueError(f'[lab] {name} = {value}: outside the [tuning] bounds {lo} to {hi}')
    return f


CURRENCIES = ('USD',)


@dataclass(frozen=True)
class CostSettings:
    """[costs]: what the fund spends, in real money (docs/ceo-plan.md, work package 17). Every amount is a
    placeholder (0) until the owner sets it. The tax provision rate is the share of positive realised
    income set aside; it is not tax advice: set it with an accountant."""
    currency: str = 'USD'
    hosting_monthly: float = 0.0
    salary_monthly: float = 0.0
    tokens_monthly_budget: float = 0.0   # LLM tokens: metered; this is the budget and the estimate before metering
    compute_monthly: float = 0.0         # an estimate of compute beyond hosting (optional)
    other_monthly: float = 0.0
    tax_provision_rate: float = 0.0

    @property
    def fixed_monthly(self) -> float:
        """Hosting, salary, compute and other: the lines charged from the .ini every day."""
        return self.hosting_monthly + self.salary_monthly + self.compute_monthly + self.other_monthly

    @property
    def configured(self) -> bool:
        """False while every amount is still the placeholder 0."""
        return (self.fixed_monthly + self.tokens_monthly_budget) > 0


def read_costs(cp: configparser.ConfigParser) -> CostSettings:
    sec = 'costs'
    currency = cp.get(sec, 'currency').strip().upper()
    if currency not in CURRENCIES:
        raise ValueError(f'[costs] currency = {currency!r}: only USD is supported')
    c = CostSettings(currency=currency, **{k: cp.getfloat(sec, k) for k in (
        'hosting_monthly', 'salary_monthly', 'tokens_monthly_budget', 'compute_monthly', 'other_monthly',
        'tax_provision_rate')})
    for k in ('hosting_monthly', 'salary_monthly', 'tokens_monthly_budget', 'compute_monthly', 'other_monthly'):
        if getattr(c, k) < 0:
            raise ValueError(f'[costs] {k} = {getattr(c, k)}: expected 0 or more')
    if not 0 <= c.tax_provision_rate < 1:
        raise ValueError(f'[costs] tax_provision_rate = {c.tax_provision_rate}: expected a fraction from 0 up to 1')
    return c


@dataclass(frozen=True)
class CeoSettings:
    """[ceo]: the headline's alert thresholds and the Bayesian runway forecast (docs/ceo-plan.md)."""
    db: str = ''                          # empty: <data dir>/ceo.sqlite3
    p_close_12m_warn: float = 0.2         # runway: warn above this chance of closing within 12 months
    p_close_12m_critical: float = 0.5
    runway_warn_months: float = 6.0       # ... or when the median runway is under this
    runway_critical_months: float = 3.0
    negative_cash_flow_months: int = 2    # net cash flow: critical when negative this many 30-day periods running
    drawdown_warn: float = 0.5            # drawdown as a share of its limit
    drawdown_critical: float = 0.8
    benchmark_days: int = 90              # return vs benchmark: the trailing window
    default_reserve_months: float = 6.0   # the solvency reserve when no solvency directive sets one
    close_reserve_months: float = 1.0     # the forecast closes the fund when NAV can't cover this many months of costs
    horizon_months: int = 24
    paths: int = 2000
    seed: int = 0
    prior_days: float = 30.0              # the sceptical prior's weight, in pseudo-days of evidence
    prior_vol_annual: float = 0.6         # the prior's annualised volatility of daily returns
    prior_edge_annual: float = 0.5        # one standard deviation of the annual edge the prior allows (0: tied to prior_days)
    innovation_df: float = 4.0            # Student-t degrees of freedom of simulated daily returns
    token_cost_uncertainty: float = 0.5   # lognormal sigma of the monthly token cost in the forecast
    check_seconds: float = 600.0          # how often the background task looks for a new day


def read_ceo(cp: configparser.ConfigParser, resolve=str) -> CeoSettings:
    sec = 'ceo'
    db = cp.get(sec, 'db').strip()
    ints = ('negative_cash_flow_months', 'benchmark_days', 'horizon_months', 'paths', 'seed')
    kw = {f.name: (cp.getint(sec, f.name) if f.name in ints else cp.getfloat(sec, f.name))
          for f in dataclasses.fields(CeoSettings) if f.name != 'db'}
    c = CeoSettings(db=resolve(db) if db else '', **kw)

    def bad(name, want):
        return ValueError(f'[ceo] {name} = {getattr(c, name)}: expected {want}')

    if not 0 < c.p_close_12m_warn <= c.p_close_12m_critical < 1:
        raise bad('p_close_12m_warn', 'a fraction above 0, at most p_close_12m_critical, below 1')
    if not 0 <= c.runway_critical_months <= c.runway_warn_months:
        raise bad('runway_critical_months', '0 or more and at most runway_warn_months')
    if c.negative_cash_flow_months < 1:
        raise bad('negative_cash_flow_months', '1 or more')
    if not 0 < c.drawdown_warn <= c.drawdown_critical <= 1:
        raise bad('drawdown_warn', 'fractions with 0 < drawdown_warn <= drawdown_critical <= 1')
    if c.benchmark_days < 2:
        raise bad('benchmark_days', '2 or more')
    for name in ('default_reserve_months', 'close_reserve_months', 'token_cost_uncertainty', 'prior_edge_annual'):
        if getattr(c, name) < 0:
            raise bad(name, '0 or more')
    if c.horizon_months < 12:
        raise bad('horizon_months', '12 or more (the headline reports the chance of closing within 12 months)')
    if c.paths < 100:
        raise bad('paths', '100 or more')
    for name in ('prior_days', 'prior_vol_annual', 'check_seconds'):
        if not getattr(c, name) > 0:
            raise bad(name, 'more than 0')
    if not c.innovation_df > 2:
        raise bad('innovation_df', 'more than 2 (a finite variance)')
    return c


EFFORTS = ('low', 'medium', 'high', 'xhigh', 'max')
PRICE_KEYS = ('price_input_per_mtok', 'price_output_per_mtok', 'price_cache_read_per_mtok',
              'price_cache_write_per_mtok')


@dataclass(frozen=True)
class AssistantSettings:
    """[assistant]: the assistant panel and its Claude model (docs/ceo-plan.md, work package 23). It is on only
    when `enabled` is true AND the server has a Claude credential (`ant auth login`, or ANTHROPIC_API_KEY in
    the environment). Credentials never go in the .ini. Prices are USD per million tokens, for the meter."""
    enabled: bool = False
    model: str = 'claude-opus-5-5'
    effort: str = 'low'                   # output_config effort: low, medium, high, xhigh or max
    max_iterations: int = 8               # model calls per question (tool rounds); at the cap the reply stops
    max_tokens: int = 16000
    price_input_per_mtok: float = 4.0
    price_output_per_mtok: float = 20.0
    price_cache_read_per_mtok: float = 0.2
    price_cache_write_per_mtok: float = 5.0


def read_assistant(cp: configparser.ConfigParser) -> AssistantSettings:
    sec = 'assistant'
    a = AssistantSettings(enabled=cp.getboolean(sec, 'enabled'), model=cp.get(sec, 'model').strip(),
                          effort=cp.get(sec, 'effort').strip().lower(), max_iterations=cp.getint(sec, 'max_iterations'),
                          max_tokens=cp.getint(sec, 'max_tokens'), **{k: cp.getfloat(sec, k) for k in PRICE_KEYS})
    if not a.model or not _MODEL.match(a.model):
        raise ValueError(f'[assistant] model = {a.model!r}: expected a model id such as claude-opus-5-5')
    if a.effort not in EFFORTS:
        raise ValueError(f'[assistant] effort = {a.effort!r}: expected one of {", ".join(EFFORTS)}')
    if not 1 <= a.max_iterations <= 50:
        raise ValueError(f'[assistant] max_iterations = {a.max_iterations}: expected 1 to 50')
    if not 1 <= a.max_tokens <= 128000:
        raise ValueError(f'[assistant] max_tokens = {a.max_tokens}: expected 1 to 128000')
    for k in PRICE_KEYS:
        v = getattr(a, k)
        if not (math.isfinite(v) and v >= 0):
            raise ValueError(f'[assistant] {k} = {v}: expected a finite price of 0 or more')
    return a


@dataclass(frozen=True)
class PaySettings:
    """[pay]: what the CEO wants to take home, and the income tax on a salary that pays it (sims/pay.py). The defaults are
    Australian resident rates for 2026-27 and the Medicare levy. An estimate, not tax advice."""
    goal_after_tax: float = 100_000.0     # a year, in `currency`
    currency: str = 'AUD'
    usd_rate: float = 0.65                # US dollars for one unit of `currency`
    tax_brackets: tuple[tuple[float, float], ...] = ((0.0, 0.0), (18_200.0, 0.15), (45_000.0, 0.30), (135_000.0, 0.37), (190_000.0, 0.45))
    levy: float = 0.02                    # on the whole salary


def read_pay(cp: configparser.ConfigParser) -> PaySettings:
    sec = 'pay'

    def bad(name: str, want: str) -> ValueError:
        return ValueError(f'[pay] {name} = {cp.get(sec, name)}: expected {want}')

    def number(name: str, above: float, most: float) -> float:
        want = f'a number above {above:g}, at most {most:g}' if above >= 0 else f'a number from 0 to {most:g}'
        try:
            x = cp.getfloat(sec, name)
        except ValueError:
            raise bad(name, want) from None
        if not above < x <= most:
            raise bad(name, want)
        return x

    try:
        pairs = [x.split(':') for x in cp.get(sec, 'tax_brackets').split(',')]
        brackets = tuple((float(a), float(b)) for a, b in pairs)
    except ValueError:
        raise bad('tax_brackets', 'income: rate, ... such as 0: 0, 18200: 0.15') from None
    levy, currency = number('levy', -1e-12, 0.2), cp.get(sec, 'currency').strip().upper()
    overs = [a for a, _ in brackets]
    if overs[0] != 0 or any(a >= b for a, b in zip(overs, overs[1:])) or not all(0 <= r <= 0.75 for _, r in brackets):
        raise bad('tax_brackets', 'incomes that start at 0 and go up, each with a rate from 0 to 0.75')
    if not re.fullmatch('[A-Z]{3}', currency):
        raise bad('currency', 'three letters, such as AUD or USD')
    return PaySettings(goal_after_tax=number('goal_after_tax', 0, 1e7), currency=currency, usd_rate=number('usd_rate', 0, 1000),
                       tax_brackets=brackets, levy=levy)


@dataclass(frozen=True)
class SimSettings:
    """[sims]: simulations of the whole fund on synthetic markets (docs/simulations.md). Their results stay in a file
    of their own and never reach the live fund."""
    enabled: bool = True
    db: str = ''                          # empty: <data dir>/sims.sqlite3
    max_workers: int = 0                  # 0: as [compute] max_workers
    history_start: dt.date = dt.date(2020, 10, 1)    # the recorded days the synthetic markets are drawn from
    history_end: dt.date = dt.date(2026, 12, 1)
    agents_per_room: int = 120            # a study (sims/studies.py): agents that train once on the recorded days ...
    generations: int = 40                 # ... and the lessons each has before the funds start
    symbols: tuple[str, ...] = tuple(x.strip() for x in DEFAULTS['sims']['symbols'].split(','))


def read_sims(cp: configparser.ConfigParser, resolve=str) -> SimSettings:
    sec = 'sims'

    def day(key):
        try:
            return dt.date.fromisoformat(cp.get(sec, key).strip())
        except ValueError:
            raise ValueError(f'[sims] {key}: expected YYYY-MM-DD') from None

    db = cp.get(sec, 'db').strip()
    s = SimSettings(enabled=cp.getboolean(sec, 'enabled'), db=resolve(db) if db else '', max_workers=cp.getint(sec, 'max_workers'),
                    history_start=day('history_start'), history_end=day('history_end'),
                    agents_per_room=cp.getint(sec, 'agents_per_room'), generations=cp.getint(sec, 'generations'),
                    symbols=tuple(x.strip() for x in cp.get(sec, 'symbols').split(',') if x.strip()))
    if s.max_workers < 0:
        raise ValueError(f'[sims] max_workers = {s.max_workers}: expected 0 or more')
    for name, most in (('agents_per_room', 480), ('generations', 500)):
        if not 1 <= getattr(s, name) <= most:
            raise ValueError(f'[sims] {name} = {getattr(s, name)}: expected 1 to {most}')
    if (s.history_end - s.history_start).days < 730:       # training, the final test and the days kept back share them
        raise ValueError('[sims] history_start and history_end: expected at least two years of recorded days')
    for x in s.symbols:
        if not _SYMBOL.match(x):
            raise ValueError(f'[sims] symbols: {x!r} is not a symbol such as BTCUSDT')
    if not {'BTCUSDT', 'ETHUSDT'} <= set(s.symbols):
        raise ValueError('[sims] symbols: BTCUSDT and ETHUSDT are needed')
    return s


@dataclass(frozen=True)
class Settings:
    host: str = '127.0.0.1'
    port: int = 8000
    static_dir: str | None = None
    heartbeat_seconds: float = 15.0
    data_dir: str = os.path.join(REPO_ROOT, 'var')
    runs_dir: str = os.path.join(REPO_ROOT, 'fixtures', 'golden')
    feed: str = 'none'
    desk: str = 'auto'                    # [desk] enabled: the live desk (live/desk.py)
    markets: str = 'auto'                 # [markets] enabled: the market leaderboards (markets/)
    data_mode: str = 'stub'
    market: str = 'archive'
    refresh_seconds: float = 3600.0
    market_cutoff: dt.date | None = None  # fixtures market only: pretend the archive ends here
    dev_market: bool = False              # fixtures market only: POST /api/dev/market moves the cutoff
    max_gross_leverage: float = 3.0       # [risk]: advisory limits for the floor risk manager
    max_trial_drawdown: float = 0.2
    max_floor_drawdown: float = 0.1
    compute: ComputeSettings = field(default_factory=ComputeSettings)
    universe_size: int = 50               # [data]: symbols in the lab's default universe
    cache_max_gb: float = 20.0            # [data]: disk cap of the lab's market cache
    lab: LabSettings = field(default_factory=LabSettings)
    fund: FundSettings = field(default_factory=FundSettings)
    costs: CostSettings = field(default_factory=CostSettings)
    ceo: CeoSettings = field(default_factory=CeoSettings)
    sims: SimSettings = field(default_factory=SimSettings)
    pay: PaySettings = field(default_factory=PaySettings)
    assistant: AssistantSettings = field(default_factory=AssistantSettings)
    ticker_symbols: tuple[str, ...] = tuple(x.strip() for x in DEFAULTS['feed']['ticker_symbols'].split(','))
    extra: dict = field(default_factory=dict)

    @property
    def desk_on(self) -> bool:
        """Whether strategies trade as the market does. auto: when live prices are on and the server keeps a store."""
        if self.desk == 'auto':
            return self.feed == 'binance' and self.market == 'archive' and self.data_mode == 'store'
        return self.desk == 'true'

    @property
    def markets_on(self) -> bool:
        """Whether the market leaderboards read public prices. auto: when live prices are on."""
        return self.feed == 'binance' if self.markets == 'auto' else self.markets == 'true'

    @property
    def fund_db(self) -> str:
        """The strategy pool's SQLite file: [fund] db, or <data dir>/fund.sqlite3."""
        return self.fund.db or os.path.join(self.data_dir, 'fund.sqlite3')

    @property
    def ceo_db(self) -> str:
        """The treasury's, directives' and forecasts' SQLite file: [ceo] db, or <data dir>/ceo.sqlite3."""
        return self.ceo.db or os.path.join(self.data_dir, 'ceo.sqlite3')

    @property
    def sims_db(self) -> str:
        """The simulations' SQLite file: [sims] db, or <data dir>/sims.sqlite3."""
        return self.sims.db or os.path.join(self.data_dir, 'sims.sqlite3')

    @property
    def lab_db(self) -> str:
        """The lab's SQLite file: [compute] db, or <data dir>/lab.sqlite3."""
        return self.compute.db or os.path.join(self.data_dir, 'lab.sqlite3')


def load(path: str | None = None) -> Settings:
    """Read settings from `path` (or $TRADING_AGENTS_CONFIG, or server/config.ini if present).

    Relative paths in the file are resolved against the file's directory; with no file,
    against server/.
    """
    path = path or os.environ.get('TRADING_AGENTS_CONFIG') or os.path.join(SERVER_DIR, 'config.ini')
    cp = configparser.ConfigParser()
    cp.read_dict(DEFAULTS)
    base = SERVER_DIR
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            cp.read_file(f)
        base = os.path.dirname(os.path.abspath(path))

    def resolve(p: str) -> str:
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(base, p))

    static = cp.get('server', 'static_dir').strip()
    mode = cp.get('data', 'mode').strip().lower()
    market = cp.get('data', 'market').strip().lower()
    if mode not in DATA_MODES:
        raise ValueError(f'[data] mode = {mode!r}: expected one of {", ".join(DATA_MODES)}')
    if market not in MARKETS:
        raise ValueError(f'[data] market = {market!r}: expected one of {", ".join(MARKETS)}')
    feed = cp.get('feed', 'kind').strip().lower()
    if feed not in FEEDS:
        raise ValueError(f'[feed] kind = {feed!r}: expected one of {", ".join(FEEDS)}')
    desk = cp.get('desk', 'enabled').strip().lower()
    if desk not in DESK_MODES:
        raise ValueError(f'[desk] enabled = {desk!r}: expected one of {", ".join(DESK_MODES)}')
    markets = cp.get('markets', 'enabled').strip().lower()
    if markets not in DESK_MODES:
        raise ValueError(f'[markets] enabled = {markets!r}: expected one of {", ".join(DESK_MODES)}')
    cutoff = cp.get('data', 'cutoff').strip()
    dev_market = cp.getboolean('dev', 'market_controls')
    if (cutoff or dev_market) and market != 'fixtures':
        raise ValueError('[data] cutoff and [dev] market_controls need [data] market = fixtures')
    lev = cp.getfloat('risk', 'max_gross_leverage')
    trial_dd = cp.getfloat('risk', 'max_trial_drawdown')
    floor_dd = cp.getfloat('risk', 'max_floor_drawdown')
    if not lev > 0:
        raise ValueError(f'[risk] max_gross_leverage = {lev}: expected more than 0')
    for name, v in (('max_trial_drawdown', trial_dd), ('max_floor_drawdown', floor_dd)):
        if not 0 < v < 1:
            raise ValueError(f'[risk] {name} = {v}: expected a fraction between 0 and 1')
    universe_size = cp.getint('data', 'universe_size')
    cache_max_gb = cp.getfloat('data', 'cache_max_gb')
    if universe_size < 1:
        raise ValueError(f'[data] universe_size = {universe_size}: expected 1 or more')
    if not cache_max_gb > 0:
        raise ValueError(f'[data] cache_max_gb = {cache_max_gb}: expected more than 0')
    compute = _compute(cp, resolve)
    lab = _lab(cp)
    fund = _fund(cp, resolve, lab)
    costs = read_costs(cp)
    ceo = read_ceo(cp, resolve)
    assistant = read_assistant(cp)
    ticker = tuple(x.strip().upper() for x in cp.get('feed', 'ticker_symbols').split(',') if x.strip())
    for x in ticker:
        if not _SYMBOL.match(x):
            raise ValueError(f'[feed] ticker_symbols: {x!r} is not a symbol such as BTCUSDT')
    extra = {s: dict(cp.items(s)) for s in cp.sections() if s not in DEFAULTS}
    return Settings(
        host=cp.get('server', 'host'),
        port=cp.getint('server', 'port'),
        static_dir=resolve(static) if static else None,
        heartbeat_seconds=cp.getfloat('server', 'heartbeat_seconds'),
        data_dir=resolve(cp.get('data', 'dir')),
        runs_dir=resolve(cp.get('data', 'runs_dir')),
        feed=feed,
        desk=desk,
        markets=markets,
        data_mode=mode,
        market=market,
        refresh_seconds=cp.getfloat('data', 'refresh_seconds'),
        market_cutoff=dt.date.fromisoformat(cutoff) if cutoff else None,
        dev_market=dev_market,
        max_gross_leverage=lev,
        max_trial_drawdown=trial_dd,
        max_floor_drawdown=floor_dd,
        compute=compute,
        universe_size=universe_size,
        cache_max_gb=cache_max_gb,
        lab=lab,
        fund=fund,
        costs=costs,
        ceo=ceo,
        sims=read_sims(cp, resolve),
        pay=read_pay(cp),
        assistant=assistant,
        ticker_symbols=ticker,
        extra=extra,
    )
