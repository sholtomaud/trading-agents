"""Pydantic models for every object in docs/schema-v0.md.

These are the source of truth for the API and the stream. `tools/export_contract.py` turns
them into contract/openapi.json, contract/asyncapi.json and contract/types.ts.
"""
from __future__ import annotations

import datetime as dt
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 0

Engine = Literal['velez_gate', 'trend', 'carry']
TrialStatus = Literal['waiting', 'running', 'finished', 'halted']
EventKind = Literal['trial_started', 'day_closed', 'position_opened', 'position_closed', 'data_late',
                    'funding_published', 'halted', 'resumed', 'error', 'risk_breach', 'risk_cleared',
                    'alert_raised', 'alert_cleared', 'directive_breach', 'directive_cleared',
                    'strategy_joined', 'strategy_ranked', 'strategy_probation', 'strategy_retired', 'rebalanced',
                    'capital_split', 'gate_tuned', 'risk_call', 'settings_changed', 'owner_capital']
FeedState = Literal['ok', 'lagging', 'down']



class Model(BaseModel):
    # Fields with defaults are always present in what the server sends, so the generated
    # client types mark them required.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


# [date, value]: one point per calendar day, mark-to-market at the close, after fees.
EquityPoint = tuple[dt.date, float]


class Benchmark(Model):
    name: str
    equity: list[EquityPoint]


class Trade(Model):
    """A velez-run/v1 trade plus where it came from. Open positions have exit_time, exit_price and pnl null."""
    model_config = ConfigDict(extra='allow', json_schema_serialization_defaults_required=True)

    trial_id: str
    index: int = Field(description='Position in the run file\'s trades array')
    symbol: str = Field(description='BTCUSDT, or the coin for carry legs')
    entry_time: str
    exit_time: str | None
    side: str
    entry_price: float
    exit_price: float | None
    notional: float
    fee: float
    pnl: float | None


Position = Trade


class TrialSummary(Model):
    """A Trial without its equity and benchmark series (GET /api/trials)."""
    id: str
    name: str
    engine: Engine
    bar: str | None
    frozen_on: dt.date
    trial_start: dt.date
    planned_days: int
    why: str
    caveat: str | None
    status: TrialStatus
    start_capital: float
    open_positions: list[Trade]
    trade_count: int
    fees_paid: float
    data_as_of: dt.date | None
    estimated: bool


class Trial(TrialSummary):
    """One frozen candidate on forward paper trial."""
    equity: list[EquityPoint]
    benchmark: Benchmark | None


class Event(Model):
    seq: int
    ts: dt.datetime
    kind: EventKind
    trial_id: str | None
    message: str


class Status(Model):
    version: str
    mode: Literal['paper'] = 'paper'
    started_at: dt.datetime
    data_as_of: dt.date | None
    feed: FeedState
    next_refresh_at: dt.datetime | None


class Candidate(Model):
    """A frozen candidate definition as stored in velez-agent, without its genome."""
    model_config = ConfigDict(extra='allow', json_schema_serialization_defaults_required=True)

    id: str
    name: str
    engine: Engine
    trial_start: dt.date
    why: str


# ---------------------------------------------------------------- the trading floor (v0 addition)

AgentStateName = Literal['waiting', 'flat', 'in_position']


class FloorPosition(Model):
    """One open position or carry leg, marked to the latest live price when there is one."""
    trial_id: str
    symbol: str = Field(description='The price feed symbol it is marked with: BTCUSDT or ETHUSDT')
    leg: str = Field(description='long, short, or for carry: long spot / short perp')
    side: Literal['long', 'short']
    units: float = Field(description='Coins held: notional / price')
    entry_time: str
    entry_price: float
    entry_notional: float
    ref_price: float = Field(description='The price the agent\'s base_equity already includes this position at')
    pnl_since: Literal['entry', 'last_close'] = Field(description='What unrealised_pnl is measured from')
    note: str | None
    price: float | None = Field(description='Latest live price; null without a live price')
    exposure: float | None = Field(description='|units x price|, intraday estimate')
    unrealised_pnl: float | None = Field(description='Side-aware change since ref_price, intraday estimate')


class AgentState(Model):
    """What one paper-trial agent is doing now, from its run document and the live prices."""
    trial_id: str
    name: str
    engine: Engine
    status: TrialStatus
    state: AgentStateName
    decision_every_seconds: int = Field(description='The engine decides at each close of this many seconds (UTC)')
    next_decision_at: dt.datetime
    inputs_through: dt.datetime | None = Field(description='End of the last complete day the agent has been replayed on')
    waiting_for: str
    hedged: bool
    positions: list[FloorPosition]
    mark_date: dt.date | None
    mark_equity: float | None
    peak_equity: float | None
    base_equity: float | None = Field(description='Equity with every position at its ref_price')
    equity_basis: str
    gross_exposure_ref: float = Field(description='Gross exposure at the positions\' ref prices (no live price needed)')
    net_exposure_ref: float
    leverage_ref: float | None
    intraday_equity: float | None
    unrealised_pnl: float | None
    gross_exposure: float | None
    net_exposure: float | None
    leverage: float | None
    drawdown: float | None = Field(description='From the peak daily mark, on intraday equity when live, else the mark')


class LedgerRow(Model):
    """Cash in and out for one trial (trial_id null: the whole floor)."""
    trial_id: str | None
    name: str
    cash_in: float = Field(description='Starting capital')
    fees_paid: float
    realised_pnl: float | None = Field(description='Closed trades, after fees; null where the engine has none to separate')
    unrealised_pnl: float | None = Field(description='Intraday estimate; null without live prices')
    funding: float | None = Field(description='Null where it cannot be separated exactly from the marks')
    funding_note: str | None
    equity: float = Field(description='Last daily mark (starting capital before the first)')
    deployed: float = Field(description='Capital in open positions')
    cash: float
    basis: str


class RiskLimits(Model):
    max_gross_leverage: float = 3.0
    max_trial_drawdown: float = 0.2
    max_floor_drawdown: float = 0.1


class Breach(Model):
    key: str
    scope: Literal['trial', 'floor']
    trial_id: str | None
    metric: Literal['gross_leverage', 'drawdown']
    value: float
    limit: float
    since: dt.datetime
    message: str


class FloorTotals(Model):
    mark_equity: float = Field(description='Sum of the last daily marks (starting capital for waiting trials)')
    peak_equity: float = Field(description='Peak of the summed daily marks')
    equity: float | None = Field(description='Intraday estimate; null without live prices')
    unrealised_pnl: float | None
    gross_exposure: float | None
    net_exposure: float | None
    leverage: float | None
    gross_exposure_ref: float
    net_exposure_ref: float
    leverage_ref: float | None
    drawdown: float
    worst_trial_id: str | None
    worst_trial_drawdown: float | None


class FloorPrice(Model):
    symbol: str
    close: float
    t: dt.datetime
    received_at: dt.datetime


class FloorSnapshot(Model):
    """The trading floor: agents, intraday exposure, the cash ledger and the advisory risk manager."""
    as_of: dt.datetime
    data_as_of: dt.date | None
    feed: FeedState
    feed_kind: Literal['binance', 'fake', 'none']
    simulated_prices: bool = Field(description='True for the fake feed: recorded closes replayed, not live prices')
    live: bool = Field(description='A price fresher than live_for_seconds and the feed is not down')
    live_for_seconds: int
    prices: list[FloorPrice]
    price_age_seconds: int | None
    agents: list[AgentState]
    totals: FloorTotals
    ledger: list[LedgerRow]
    limits: RiskLimits
    breaches: list[Breach]
    advisory: str


# ---------------------------------------------------------------- stream payloads

class SnapshotData(Model):
    # floor is optional (a v0 addition), so its default must not make it required.
    model_config = ConfigDict(json_schema_serialization_defaults_required=False)

    server_id: str
    status: Status
    trials: list[Trial]
    events: list[Event]
    floor: FloorSnapshot | None = None


class MarkData(Model):
    trial_id: str
    date: dt.date
    equity: float
    benchmark: float | None


class TradeData(Model):
    trial_id: str
    trade: Trade


class PriceData(Model):
    symbol: str
    t: dt.datetime
    close: float


class HeartbeatData(Model):
    pass


class _Envelope(Model):
    v: Literal[0] = SCHEMA_VERSION
    seq: int
    ts: dt.datetime


class SnapshotMessage(_Envelope):
    type: Literal['snapshot'] = 'snapshot'
    data: SnapshotData


class MarkMessage(_Envelope):
    type: Literal['mark'] = 'mark'
    data: MarkData


class TradeMessage(_Envelope):
    type: Literal['trade'] = 'trade'
    data: TradeData


class TrialMessage(_Envelope):
    type: Literal['trial'] = 'trial'
    data: Trial


class EventMessage(_Envelope):
    type: Literal['event'] = 'event'
    data: Event


class PriceMessage(_Envelope):
    type: Literal['price'] = 'price'
    data: PriceData


class StatusMessage(_Envelope):
    type: Literal['status'] = 'status'
    data: Status


class HeartbeatMessage(_Envelope):
    type: Literal['heartbeat'] = 'heartbeat'
    data: HeartbeatData


class PoolLoad(Model):
    """One reading of the machine (lab/resources.py): inside a container, the container's VM or cgroup."""
    source: Literal['linux', 'cgroup', 'macos']
    cpus: float = Field(description='CPUs the pool may use: cores, or the cgroup quota if lower')
    load1: float | None
    cpu_headroom: float = Field(description='Free share of CPU, 0 to 1')
    mem_total: int | None
    mem_available: int | None
    mem_headroom: float = Field(description='Free share of memory, 0 to 1')
    cpu_pressure: float | None = Field(description='PSI "some avg10" as a fraction; null where not available')
    mem_pressure: float | None


class PoolRoom(Model):
    room_id: str
    share: float
    queued: int
    running: int
    done: int
    failed: int


class PoolStats(Model):
    """The lab's job pool (GET /api/lab/pool). `enabled` is false, with zeros, when [compute] is off."""
    enabled: bool
    paused: bool = False
    limited_by: Literal['paused', 'battery', 'quiet_hours', 'memory', 'headroom'] | None = Field(
        None, description='Why the pool runs fewer workers than its hard maximum, if it does')
    target: int = Field(0, description='Workers the pool may run now')
    hard_max: int = 0
    workers: int = 0
    running: int = 0
    queued: int = 0
    done: int = 0
    failed: int = 0
    rooms: list[PoolRoom] = []
    load: PoolLoad | None = None
    power: Literal['mains', 'battery', 'unknown'] = 'unknown'
    quiet_hours: str | None = None
    min_cpu_headroom: float = 0.0
    min_mem_headroom: float = 0.0
    sampled_at: dt.datetime | None = None


# -- the lab: rooms of trainee agents (docs/rooms-plan.md, work packages 11 and 12) -------------
# Every number below is a backtest (train, validation or test window) on real archive data with
# full costs. None of it is forward paper evidence: that comes only from the trading floor.

AgentStateName = Literal['idle', 'searching', 'evaluating', 'graduated', 'struck', 'retired']
FloorName = Literal['directional', 'market_neutral']


class LabWindow(Model):
    start: dt.date
    end: dt.date = Field(description='Exclusive')


class LabWindows(Model):
    train: LabWindow
    validation: LabWindow
    test: LabWindow


class LabGateRules(Model):
    min_sharpe: float = Field(description='Test-window Sharpe at least this, after full costs')
    min_trades: int = Field(description='At least this many test-window trades')
    min_validation_sharpe: float = Field(description='A candidate goes to the test window only from here')
    min_validation_trades: int


class LabStateCounts(Model):
    idle: int = 0
    searching: int = 0
    evaluating: int = 0
    graduated: int = 0
    struck: int = 0
    retired: int = 0


class LabJobCounts(Model):
    queued: int = 0
    running: int = 0
    done: int = 0
    failed: int = 0


class LabArchive(Model):
    filled: int = Field(description='Cells of the diversity archive holding a candidate')
    cells: int
    bins: int = Field(description='Bins per behaviour axis (holding time, turnover, net exposure, long share)')


class LabRoom(Model):
    id: str
    name: str
    floor: FloorName
    families: list[str]
    universe: list[str]
    agents: int = Field(description='Agents still learning (idle, searching or evaluating)')
    states: LabStateCounts
    trials: int = Field(description='Train and validation evaluations in the ledger')
    tests: int = Field(description='Candidates scored on the test window (gate verdicts)')
    graduations: int
    jobs: LabJobCounts
    share: float
    compute_share: float = Field(description="The room's fraction of the pool's slots")
    archive: LabArchive


class LabRooms(Model):
    """GET /api/lab/rooms. `enabled` is false, with no rooms, when [lab] is off."""
    enabled: bool
    running: bool = Field(False, description='The rooms are training ([compute] enabled); false: the lab is shown as it was left')
    rooms: list[LabRoom] = []
    windows: LabWindows | None = None
    gate: LabGateRules | None = None
    families: list[str] = []
    generation_seconds: float = 0.0
    agents_per_room: int = 0


class LabTestSummary(Model):
    passed: bool
    sharpe: float | None
    trades: int | None
    total_return: float | None
    buy_and_hold_return: float | None
    deflated_sharpe: float | None


class LabAgentSummary(Model):
    id: str
    room_id: str
    family: str
    state: AgentStateName
    generation: int
    trials: int
    best_train: float | None = Field(description='Best train-window Sharpe (backtest)')
    best_validation: float | None = Field(description='Best validation-window Sharpe (backtest)')
    test: LabTestSummary | None = Field(description='Its latest test-window verdict, if any')
    tests: int
    strikes: int
    stagnant: int = Field(description='Generations since its validation score last improved')
    note: str | None
    last_activity: str


class LabAgentPage(Model):
    total: int
    offset: int
    limit: int
    counts: LabStateCounts
    agents: list[LabAgentSummary]


class LabCurvePoint(Model):
    generation: int
    best_train: float | None
    median_train: float | None
    validation: float | None = Field(description="Validation Sharpe of this generation's selected candidate")
    best_validation: float | None
    evaluated: int
    novel: int = Field(description="Candidates that landed in an empty cell of the room's archive")
    created_at: str


class LabMetrics(Model):
    sharpe: float | None = None
    total_return: float | None = None
    max_dd: float | None = None
    trades: int | None = None
    win_rate: float | None = None
    fees: float | None = None
    buy_and_hold_return: float | None = None
    days: int | None = None


class LabCandidate(Model):
    trial_id: int
    window: Literal['train', 'validation']
    params: str = Field(description='A short summary of the configuration')
    symbols: list[str]
    metrics: LabMetrics
    train: LabMetrics | None = Field(description='The same candidate on the train window (validation rows)')
    behaviour: list[float]
    tested: bool
    created_at: str


class LabGateReason(Model):
    rule: str
    passed: bool
    value: float | None
    threshold: float | None
    text: str


class LabGateVerdict(Model):
    id: int
    trial_id: int
    passed: bool
    reasons: list[LabGateReason]
    metrics: LabMetrics | None
    deflated_sharpe: float | None = Field(description='Probability the true Sharpe beats the best of n_trials no-edge tries')
    n_trials: int
    window: dict[str, str]
    created_at: str


class LabGraduate(Model):
    """A candidate that passed the gate, frozen: it never changes again."""
    id: int
    agent_id: str
    room_id: str
    floor: FloorName
    family: str
    params: dict[str, Any]
    params_summary: str
    symbols: list[str]
    code_hash: str
    data_cutoff: dt.date = Field(description='End of the test window: the graduate has seen no data after it')
    windows: LabWindows
    validation: LabMetrics
    test: LabMetrics
    deflated_sharpe: float | None
    n_trials: int
    trial_id: int
    created_at: str


class LabRoomRef(Model):
    id: str
    name: str
    floor: FloorName
    universe: list[str]


class LabAgentDetail(LabAgentSummary):
    seed: int
    retired_reason: str | None
    created_at: str
    next_step_at: str | None
    parent: str | None = Field(description='Summary of the configuration it is mutating')
    room: LabRoomRef | None
    windows: LabWindows
    curve: list[LabCurvePoint]
    candidates: list[LabCandidate] = Field(description='Its best candidates by validation Sharpe')
    behaviour: list[float] | None = Field(description='Behaviour of its best validation candidate')
    gate: list[LabGateVerdict]
    recent: list[LabCandidate]
    graduate: LabGraduate | None
    room_trials: int



class LabCandidateRow(Model):
    """One configuration a trainee scored: backtest numbers only, never a rank (issue #10)."""
    id: int = Field(description='Its first trial id in the ledger')
    agent_id: str
    room_id: str
    family: str
    params_summary: str
    symbols: list[str]
    train_sharpe: float | None = Field(description='Train-window Sharpe after full costs (backtest)')
    validation_sharpe: float | None = Field(description='Validation-window Sharpe (backtest); null if never validated')
    evaluations: int = Field(description='Times it was evaluated (train, validation)')
    tested: bool = Field(description='Its one test-window score has been spent')
    graduated: bool = Field(description='It passed the gate and is a strategy')
    strategy_id: str | None = Field(description='Its strategy, when it graduated')
    created_at: str


class LabCandidatePage(Model):
    """GET /api/lab/candidates."""
    total: int = Field(description='Candidates matching the filters')
    evaluations: int = Field(description='Every evaluation in the ledger (train and validation rows)')
    offset: int
    limit: int
    note: str = Field(description='What these numbers are, in words')
    candidates: list[LabCandidateRow]


class LabEvaluation(Model):
    trial_id: int
    window: str
    start: dt.date
    end: dt.date
    metrics: LabMetrics
    created_at: str


class LabCandidateDetail(LabCandidateRow):
    """GET /api/lab/candidates/{id}: the full configuration and the settings it was scored under."""
    params: dict[str, Any]
    code_hash: str
    room: LabRoomRef | None
    windows: LabWindows
    gate_rules: LabGateRules
    history: list[LabEvaluation] = Field(description='Every evaluation of it, oldest first')
    gate: LabGateVerdict | None = Field(description='Its test-window verdict, if it reached the gate')
    room_trials: int = Field(description='Trials run in its room: the count the deflated Sharpe allows for')

STREAM_MESSAGES: tuple[type[_Envelope], ...] = (
    SnapshotMessage, MarkMessage, TradeMessage, TrialMessage, EventMessage, PriceMessage, StatusMessage,
    HeartbeatMessage)

StreamMessage = Annotated[Union[SnapshotMessage, MarkMessage, TradeMessage, TrialMessage, EventMessage,
                                PriceMessage, StatusMessage, HeartbeatMessage], Field(discriminator='type')]

MESSAGE_BY_TYPE: dict[str, type[_Envelope]] = {m.model_fields['type'].default: m for m in STREAM_MESSAGES}


def message(type_: str, seq: int, ts: dt.datetime, data: Any) -> _Envelope:
    """Build a stream envelope of the given type."""
    return MESSAGE_BY_TYPE[type_](seq=seq, ts=ts, data=data)


# -- the strategy pool, traders, floors and the fund (docs/rooms-plan.md, "Strategy pool") --------
# Strategies are shared within a floor and ranked on forward paper results only. Backtest numbers
# ride alongside, labelled as such, and never decide a rank.

StrategySource = Literal['seed', 'lab']
StrategyStatus = Literal['warming_up', 'active', 'probation', 'retired']
TraderStyle = Literal['top1', 'top3', 'inverse_vol', 'momentum', 'diversifier']


class ForwardStats(Model):
    """Forward paper results from the forward start to the latest complete day, after full costs."""
    days: int = Field(description='Complete days on forward paper')
    return_pct: float | None = Field(description='Total return, percent')
    sharpe: float | None = Field(description='Annualised daily Sharpe; null before min_days')
    max_drawdown: float | None = Field(description='Largest peak-to-trough fall, a fraction (0.12 = 12%)')
    vs_benchmark_pct: float | None = Field(description='Return minus buy-and-hold return, percentage points')
    trades: int = 0


class BacktestStats(Model):
    """The test-window result the strategy was frozen on. Never used to rank."""
    window_start: dt.date | None
    window_end: dt.date | None
    sharpe: float | None
    return_pct: float | None
    trades: int | None
    deflated_sharpe: float | None
    n_trials: int | None


class StrategyRef(Model):
    id: str
    name: str


class TraderRef(Model):
    id: str
    name: str
    weight: float = Field(description='Share of the trader\'s capital in this strategy, 0 to 1')


class StrategySummary(Model):
    id: str
    name: str
    floor: FloorName
    family: str
    source: StrategySource
    discovered_by: str | None = Field(description='Lab agent id, or "velez-agent" for a seed')
    symbols: list[str]
    params_summary: str
    frozen_on: dt.date
    forward_start: dt.date
    status: StrategyStatus
    rank: int | None = Field(description='Place on its floor\'s leaderboard (1 = best); null while warming up')
    forward: ForwardStats
    backtest: BacktestStats
    traders: int = Field(description='Traders holding it now')
    spark: list[float] = Field(description='Forward equity, last 60 days, as a multiple of the start (1.0)')


class Strategy(StrategySummary):
    params: dict[str, Any]
    code_hash: str | None
    trial_id: str | None = Field(description='For a seed: its trial page')
    equity: list[EquityPoint]
    benchmark: Benchmark | None
    held_by: list[TraderRef]


class Leaderboard(Model):
    floor: FloorName | None
    ranked_on: str = Field(description='What the rank uses, in words')
    min_days: int = Field(description='Forward days before a strategy is ranked')
    total: int = Field(0, description='Strategies matching the filters, on every page')
    ranked_total: int = Field(0, description='Of all strategies on these floors, how many are ranked')
    offset: int = 0
    limit: int = 100
    strategies: list[StrategySummary]


class Holding(Model):
    strategy_id: str
    strategy_name: str
    weight: float


class TraderSummary(Model):
    # pnl is newer than the rest; clients written before it treat it as absent, so it is optional in the types.
    model_config = ConfigDict(json_schema_serialization_defaults_required=False)
    id: str
    name: str
    floor: FloorName
    style: TraderStyle
    style_description: str
    capital: float = Field(description='Paper capital the floor supervisor gives it now')
    capital_share: float = Field(description='Share of the floor\'s capital, 0 to 1')
    equity_now: float
    pnl: float | None = Field(default=None, description='Dollars made or lost since the floor started. Money the '
                              'supervisor moved in or out is left out, so the traders add up to the floor')
    forward: ForwardStats
    holdings: list[Holding]
    spark: list[float]


class Rebalance(Model):
    date: dt.date
    holdings: list[Holding]
    reason: str


class Trader(TraderSummary):
    equity: list[EquityPoint]
    rebalances: list[Rebalance] = Field(description='Most recent first, at most 30')


class SupervisorRule(Model):
    """How the floor supervisor splits capital between traders, and when it last did."""
    rule: str
    last_rebalance: dt.date | None
    next_rebalance: dt.date | None


class FloorSummary(Model):
    id: FloorName
    name: str
    description: str
    rank: int | None = Field(description='Place among floors on forward results (1 = best)')
    capital: float
    equity_now: float
    forward: ForwardStats
    strategies: int
    active_strategies: int
    traders: int
    best_strategy: StrategyRef | None
    spark: list[float]


class HeldPosition(Model):
    """One leg a floor holds through one strategy, at the last daily close."""
    strategy_id: str
    strategy_name: str
    traders: int = Field(description='Traders on the floor holding this strategy')
    symbol: str
    market: Literal['spot', 'perp']
    side: Literal['long', 'short']
    value: float = Field(description='The floor\'s share of the position, USD')
    share: float = Field(description='Value over the floor\'s equity; above 1 is leveraged')
    entry_time: str
    entry_price: float | None
    mark_price: float | None = Field(description='Price at the last daily close, where the run gives it')
    hedged: bool = Field(description='The same strategy also holds the other side of this coin')


class CoinExposure(Model):
    symbol: str
    long: float
    short: float
    net: float
    hedged: float = Field(description='Long matched by a short of the same strategy, USD')
    offset: float = Field(description='Long matched only by a different strategy\'s short, USD; not a hedge')


class RiskScenario(Model):
    """Arithmetic on the positions held now, not a forecast."""
    key: Literal['fall', 'rise', 'gap']
    label: str
    pnl: float = Field(description='What the floor would gain or lose, USD')
    share: float = Field(description='The same over the floor\'s equity')


class FloorLimit(Model):
    key: Literal['drawdown', 'leverage']
    label: str
    value: float
    limit: float
    enforced: bool = Field(description='False: watched only; nothing is sold when it is passed')


class FloorRisk(Model):
    """What a floor holds, what that puts at risk and how it is hedged (exposure.py): at the last daily close, or
    with the live desk on at each strategy's last decision since."""
    model_config = ConfigDict(json_schema_serialization_defaults_required=False)

    as_of: dt.date | None
    decided_at: dt.datetime | None = Field(None, description='The newest live decision counted here; null when '
                                                             'everything is from the daily close')
    summary: str = Field(description='The whole picture in plain words')
    stance: Literal['flat', 'hedged', 'partly_hedged', 'unhedged', 'unknown']
    equity: float
    in_market: float = Field(description='Equity given to strategies holding a position, USD')
    waiting: float = Field(description='Equity given to strategies holding nothing now, USD')
    cash: float = Field(description='Equity given to no strategy, USD')
    unknown: float = Field(description='Equity given to strategies whose positions are not known, USD')
    gross: float = Field(description='Longs plus shorts, USD')
    net: float = Field(description='Longs minus shorts, USD')
    leverage: float = Field(description='Gross over equity')
    hedged_share: float | None = Field(description='Share of gross exposure hedged, 0 to 1; null without positions')
    positions: list[HeldPosition] = Field(description='Largest first')
    coins: list[CoinExposure]
    scenarios: list[RiskScenario]
    hedging: str = Field(description='How the floor hedges, or that it does not')
    remaining: list[str] = Field(description='What a hedge here does not cover')
    controls: list[str] = Field(description='Rules that act by themselves to limit losses')
    limits: list[FloorLimit]


class RiskCall(Model):
    """One trader's own decision about its risk at one daily close (risk_calls.py)."""
    date: dt.date
    trader_id: str
    trader_name: str
    action: Literal['hold', 'hedge', 'cut']
    reason: str
    kept: float = Field(description='Share of the positions its style chose that it keeps, 0 to 1')
    hedge: float = Field(description='BTC it is short as a hedge, over its equity')
    hedge_usd: float = Field(description='The same in USD at that close')
    invested: float = Field(description='Share of its equity its style put in strategies, before this decision')
    fall: float = Field(description='Below its peak, or its floor\'s peak when that is further, 0 to 1')
    drawdown_limit: float
    leverage: float | None = Field(description='Its positions over its equity before the decision; null when not known')
    leverage_limit: float


class FloorRiskCalls(Model):
    """How a floor's traders manage its risk: what each last decided and why. The agents decide; nobody is asked."""
    floor: FloorName
    deciding: bool
    since: dt.date | None = Field(description='The first close they decide at; earlier results never change')
    summary: str
    traders: list[RiskCall] = Field(description='Each trader\'s latest decision')
    history: list[RiskCall] = Field(description='The closes at which a decision changed, newest first, at most 30')
    rules: list[str] = Field(description='How they decide')


class FloorDetail(FloorSummary):
    equity: list[EquityPoint]
    supervisor: SupervisorRule
    traders_list: list[TraderSummary]
    leaderboard: list[StrategySummary]


class FloorCurve(Model):
    floor: FloorName
    name: str
    equity: list[EquityPoint] = Field(description='As a multiple of the floor\'s start (1.0), for comparison')


class LabPulse(Model):
    """The lab at a glance, for the fund overview."""
    enabled: bool
    agents: int = 0
    searching: int = 0
    evaluating: int = 0
    graduated: int = 0
    trials: int = 0
    workers: int = 0
    discovered_7d: int = Field(0, description='Strategies added to the pool in the last 7 days')


class GateSetting(Model):
    name: Literal['min_validation_sharpe', 'gate_min_sharpe', 'gate_min_trades']
    label: str
    value: float
    lo: float = Field(description='Hard floor from the .ini; the bots never go below it')
    hi: float = Field(description='Hard ceiling from the .ini')
    set_by: Literal['config', 'room_manager', 'floor_supervisor']
    changed_at: dt.datetime | None
    reason: str | None


class TuningChange(Model):
    ts: dt.datetime
    name: str
    old: float
    new: float
    by: Literal['room_manager', 'floor_supervisor']
    reason: str


class TuningState(Model):
    """Gate settings the bots tune within hard bounds, and every change they made."""
    settings: list[GateSetting]
    history: list[TuningChange] = Field(description='Most recent first, at most 100')


class BriefingLine(Model):
    key: Literal['position', 'last_change', 'why_quiet', 'results', 'freshness']
    title: str = Field(description='A short heading, e.g. "Where the money is"')
    text: str = Field(description='One or two plain sentences')
    link: str | None = Field(description='The page that shows the detail')


class Briefing(Model):
    """The fund in plain words, for the top of the CEO page and Home."""
    as_of: dt.date | None = Field(description='The close the fund is marked to')
    summary: str = Field(description='One sentence: day, how much is in the market, up or down')
    days: int = Field(description='Forward paper days so far')
    judge_days: int = Field(description='Forward days before risk-adjusted numbers are shown as meaningful')
    in_market_share: float | None = Field(description='Share of the fund with strategies that moved in the last '
                                                       'few days; null without a marked day')
    lines: list[BriefingLine]


class Fund(Model):
    """GET /api/fund: every floor side by side, ranked on forward paper results."""
    # judge_days and briefing are newer than the rest; clients written before them treat them as absent.
    model_config = ConfigDict(json_schema_serialization_defaults_required=False)
    as_of: dt.date | None
    capital: float
    equity_now: float
    forward: ForwardStats
    floors: list[FloorSummary]
    curves: list[FloorCurve]
    top_strategies: list[StrategySummary] = Field(description='The best five across floors, by forward rank')
    lab: LabPulse
    tuning: list[GateSetting]
    judge_days: int = Field(90, description='Forward days before the fund\'s Sharpe is shown as meaningful')
    briefing: Briefing | None = Field(None, description='The fund in plain words')


class DeskLeg(Model):
    """One thing a strategy holds, in dollars of its own $10,000 paper book, at its last decision."""
    strategy_id: str
    floor: str
    symbol: str
    market: Literal['spot', 'perp']
    side: Literal['long', 'short']
    units: float
    notional: float
    share: float = Field(description='Value over the strategy\'s equity; above 1 with leverage')
    entry_time: str
    entry_price: float
    mark_price: float
    ref_price: float = Field(description='The price at which `equity` already includes this leg')
    spot_ref_price: float | None = Field(description='For a perp leg: spot at the same close, when known')
    as_of: str


class DeskStrategy(Model):
    """A strategy on the live desk. It decides at the close of its own bars, whatever their size."""
    # waiting_for is newer than the rest; clients written before it treat it as absent.
    model_config = ConfigDict(json_schema_serialization_defaults_required=False)

    id: str
    name: str
    floor: str
    family: str
    status: Literal['holding', 'flat', 'waiting']
    reason: str | None = Field(description='While waiting: what for')
    interval: str | None = Field(description='Its bar: 1h, 4h, 1d, ...')
    cadence: str | None = Field(description='The same in words: every 4 hours')
    last_decision_at: dt.datetime | None
    next_decision_at: dt.datetime | None
    late: bool = Field(description='The next decision is overdue: its prices have not arrived')
    equity: float | None = Field(description='Of its own paper book at the last decision; an estimate until the daily mark')
    legs: list[DeskLeg]
    trade_count: int
    waiting_for: str | None = Field(None, description='While it holds nothing: what would open a trade')


class DeskTrade(Model):
    symbol: str
    side: str
    entry_at: dt.datetime
    exit_at: dt.datetime | None
    entry_price: float
    exit_price: float | None
    notional: float
    pnl: float | None
    exposure_after: float | None = Field(default=None, description='For a strategy that rebalances: the share invested after this trade')
    recorded_at: dt.datetime = Field(description='When the desk recorded it; later than the trade if the server was off')


class DeskDetail(DeskStrategy):
    live: bool = Field(description='False on recorded data')
    trades: list[DeskTrade] = Field(description='Newest first')


class Desk(Model):
    enabled: bool
    live: bool
    strategies: list[DeskStrategy]


class TickerItem(Model):
    symbol: str
    price: float | None
    open_24h: float | None = Field(description='Price 24 hours ago, where the feed gives it')
    t: dt.datetime | None


class Ticker(Model):
    """GET /api/ticker: the header ticker's symbols and latest prices (display only)."""
    feed: FeedState
    items: list[TickerItem]


# -- live prices and the live-marked fund (/ws/live, livefeed.py) ----------------------------------

class LivePosition(Model):
    symbol: str
    side: Literal['long', 'short']
    units: float
    price: float | None = Field(description='Latest price; null without a fresh one')
    exposure: float | None = Field(description='Units times price, USD')


class LiveStrategy(Model):
    """A strategy holding a position at its last daily mark, on its own paper capital."""
    id: str
    name: str
    floor: FloorName
    hedged: bool = Field(description='Long and short legs of the same coin, both priced at spot, so they cancel out')
    mark_equity: float
    fund_dollars: float = Field(description="What the fund's traders have in it, USD; 0 when nobody holds it")
    pnl: float | None = Field(description='Estimated gain since the last daily mark, USD; null without a fresh price')
    return_pct: float | None
    positions: list[LivePosition]


class LiveFloor(Model):
    id: FloorName
    name: str
    mark_equity: float
    pnl: float | None
    equity: float | None


class LiveIdle(Model):
    """A strategy holding nothing now: in cash until its own rules open a trade."""
    id: str
    name: str
    floor: FloorName
    fund_dollars: float = Field(description="What the fund's traders have in it, USD")
    fund_pnl: float = Field(description="The fund's gain on trades it closed since the last daily mark, USD")
    trades: int = Field(description='Trades it opened or closed since the last daily mark')
    waiting_for: str | None = Field(description='What would open a trade; null when its method names nothing')
    next_decision_at: dt.datetime | None = Field(description='Null without the live desk')


class LiveFund(Model):
    """The fund's last daily marks, moved by live prices. An estimate: official marks stay daily."""
    # idle and trades are newer than the rest; clients written before them treat them as absent.
    model_config = ConfigDict(json_schema_serialization_defaults_required=False)

    mark_date: dt.date | None
    mark_equity: float
    pnl: float | None = Field(description='Estimated gain since the last daily mark, USD; null when a held position has no price')
    equity: float | None
    floors: list[LiveFloor]
    strategies: list[LiveStrategy] = Field(description="Open positions, the fund's largest holdings first, capped")
    open: int = Field(description='Strategies with an open position')
    flat: int = Field(description='Strategies holding nothing')
    unknown: int = Field(description='Strategies whose open positions are not known')
    idle: list[LiveIdle] = Field([], description="Strategies holding nothing, the fund's largest holdings first, capped")
    trades: int = Field(0, description='Trades opened or closed on the live desk since the last daily mark')


class LiveMessage(Model):
    """Every message on /ws/live. Each one is complete, so there is no sequence number and nothing to resync."""
    v: Literal[0] = SCHEMA_VERSION
    ts: dt.datetime
    feed: FeedState
    feed_kind: Literal['binance', 'fake', 'none']
    simulated: bool = Field(description='True for the fake feed: recorded closes replayed, not live prices')
    live: bool = Field(description='The feed is up and at least one price is fresh')
    prices: list[TickerItem]
    fund: LiveFund | None = Field(description='Null until the positions have been read')


# -- market leaderboards (/ws/markets, markets/) ----------------------------------------------------

class MarketSource(Model):
    name: str
    state: Literal['waiting', 'ok', 'down']
    at: dt.datetime | None = Field(description='When it last gave data')
    delay: str = Field(description='How far behind the market its prices are, in words')


class Mover(Model):
    symbol: str
    name: str
    kind: Literal['stock', 'etf', 'crypto']
    sector: str | None
    price: float
    change_24h: float = Field(description='A fraction: 0.01 is 1%')
    volume: float = Field(description='USD traded in 24 hours, in the token this price comes from')
    live: bool = Field(description='Streamed now; false for a price read every minute or two')


class MoverList(Model):
    gainers: list[Mover]
    losers: list[Mover]


class Movers(Model):
    stocks: MoverList = Field(description='Shares and funds, priced by the tokens that follow them')
    crypto: MoverList


class SectorRow(Model):
    name: str
    change_24h: float = Field(description='Shares: the plain average of the sector. Crypto: its market value')
    change_30d: float | None
    up: int | None = Field(description='Shares rising, of `count`')
    count: int | None
    best: str | None
    worst: str | None


class Sectors(Model):
    stocks: list[SectorRow]
    crypto: list[SectorRow]


class RegionRow(Model):
    name: str
    fund: str = Field(description='The index fund the region is read from')
    change_24h: float
    change_30d: float | None


class FundRow(Model):
    group: str
    symbol: str
    name: str
    price: float
    live: bool
    paper: bool = Field(description='Our own fund: paper results to `as_of`')
    as_of: dt.date | None
    change_24h: float | None
    change_7d: float | None
    change_30d: float | None
    change_1y: float | None
    vs_sp500_30d: float | None = Field(description='30-day change less the S&P 500 fund\'s')


class PulseRow(Model):
    key: str
    name: str
    change_24h: float | None
    up: int | None
    count: int | None


class MarketsMessage(Model):
    """GET /api/markets and every message on /ws/markets: the leaderboards, complete each time. Display only."""
    v: Literal[0] = SCHEMA_VERSION
    ts: dt.datetime
    enabled: bool = Field(description='False when [markets] is off: every list is then empty')
    sources: list[MarketSource]
    movers: Movers
    sectors: Sectors
    regions: list[RegionRow]
    funds: list[FundRow]
    pulse: list[PulseRow]


# -- the CEO's view: treasury, runway, headline, alerts, directives (docs/ceo-plan.md) -------------
# Costs are real money; trading income is paper until there is real capital. The two are kept as
# separate lines and every screen says which is which.

CostKind = Literal['hosting', 'salary', 'tokens', 'compute', 'exchange_fees', 'funding', 'tax_provision', 'other']


class CostLine(Model):
    kind: CostKind
    label: str
    monthly: float = Field(description='Expected cost per month, USD')
    last_30d: float = Field(description='Charged in the last 30 days, USD')
    source: Literal['config', 'metered', 'trades', 'estimate']


class CashFlowPoint(Model):
    date: dt.date
    income: float = Field(description='Trading income that day, USD (paper)')
    costs: float = Field(description='Costs that day, USD (real or configured)')
    net: float


class Treasury(Model):
    """GET /api/treasury: what the fund earns, what it spends, and whether it can pay its bills."""
    as_of: dt.date | None
    nav: float = Field(description='Fund equity (paper) after costs paid to date, USD')
    liquid: float = Field(description='Cash plus positions that can be exited within a day, USD')
    reserve_required: float = Field(description='What the solvency directive requires to be liquid, USD')
    reserve_months: float = Field(description='Months of operating costs the reserve covers')
    costs: list[CostLine]
    costs_monthly: float
    income_30d: float = Field(description='Trading income in the last 30 days, USD (paper)')
    costs_30d: float
    net_cash_flow_30d: float
    cost_ratio: float | None = Field(description='Annual costs as a share of NAV (expense-ratio equivalent)')
    breakeven_return_pct: float | None = Field(description='Annual return needed to cover costs, percent')
    cash_flow: list[CashFlowPoint] = Field(description='Daily, oldest first, at most 365')
    paper_note: str


class RunwayBandPoint(Model):
    month: int = Field(description='Months from now')
    p10: float
    p50: float
    p90: float


class RunwayForecast(Model):
    """The Bayesian runway: months until the fund can no longer cover its costs."""
    run_at: dt.datetime
    horizon_months: int
    median_months: float | None = Field(description='Null: the median path survives the whole horizon')
    p10_months: float | None = Field(description='Pessimistic: 10% of paths close before this')
    p90_months: float | None
    p_close_12m: float = Field(description='Share of simulated paths that close within 12 months, 0 to 1')
    evidence_days: int = Field(description='Forward paper days behind the posterior')
    paths: int
    seed: int
    prior: str = Field(description='The prior, in words')
    band: list[RunwayBandPoint] = Field(description='Fund capital by month: 10th, 50th and 90th percentile')
    note: str = Field(description='Why the band is as wide as it is, in words')


class RunwayHistory(Model):
    latest: RunwayForecast | None
    history: list[RunwayForecast] = Field(description='Earlier nightly forecasts, most recent first, at most 60 '
                                                      '(their band lists are empty)')


IndicatorKey = Literal['runway', 'net_cash_flow', 'drawdown', 'return_vs_benchmark', 'directives']
Level = Literal['ok', 'warn', 'critical', 'unknown']


class Indicator(Model):
    # status_text is new; clients written before it treat it as absent, so it is optional in the types.
    model_config = ConfigDict(json_schema_serialization_defaults_required=False)
    key: IndicatorKey
    label: str
    value: float | None
    value_text: str = Field(description='The value as the page shows it, e.g. "14 months (8 to 24)"')
    detail: str = Field(description='One line under the value')
    status: Level
    status_text: str | None = Field(None, description='A word for the status when the level alone would mislead, '
                                                      'e.g. "Too early" or "Costs not set"; null for the default')
    trend: Literal['up', 'down', 'flat'] | None = Field(description='Since the previous day; null without one')
    better: Literal['up', 'down'] = Field(description='Which direction is good')
    paper: bool = Field(description='True when the number rests on paper trading income')
    glossary: str = Field(description='Key of its glossary entry')
    link: str = Field(description='The page to drill into')


class OwnerAnswer(Model):
    key: Literal['start', 'worth', 'add', 'salary', 'trading']
    question: str
    answer: str = Field(description='The answer in a few words, e.g. "Yes: about $2,000 by Mar 22, 2027"')
    why: str = Field(description='Why, in a sentence or two, from the fund\'s own money and costs')
    status: Literal['ok', 'warn', 'info', 'unknown']
    link: str | None = Field(description='Where to see the detail or change the setting')
    link_text: str | None


class Owner(Model):
    """GET /api/owner: the owner's questions about the fund's money, answered now. The fund pays costs, the
    owner's salary and owner money in the simulation exactly as it would in production."""
    as_of: dt.date | None = Field(description='The latest daily mark the money answers use')
    at: dt.datetime = Field(description='When these answers were computed')
    answers: list[OwnerAnswer]
    flows: list['CapitalFlow'] = Field(description='Money the owner put in or took out, newest first')


class CapitalFlowIn(Model):
    """POST /api/capital: money the owner puts into the fund (positive) or takes out (negative). It counts from
    the UTC day it is recorded, as fund cash outside the floors, and is never trading income."""
    usd: float = Field(description='Positive puts money in, negative takes it out')
    note: str = Field('', description='The owner\'s own words')


class CapitalFlow(CapitalFlowIn):
    id: int
    ts: dt.datetime


class FundStartIn(Model):
    directional: float = Field(ge=1, le=1e9, allow_inf_nan=False, description='USD the Directional floor starts with')
    market_neutral: float = Field(ge=1, le=1e9, allow_inf_nan=False,
                                  description='USD the Market-neutral floor starts with')
    start: dt.date | None = Field(None, description='The close the money counts from; null is the latest close')


class EarlierFund(Model):
    """A fund the owner replaced by starting again, as it stood then."""
    start: dt.date | None
    end: dt.date | None = Field(description='Its latest mark when it was replaced')
    replaced_at: dt.datetime
    capital: float = Field(description='USD it started with')
    owner_money: float = Field(description='USD the owner put in since, less what they took out')
    worth: float = Field(description='USD after every cost')
    change: float = Field(description='Worth less everything put in, USD')


class FundStart(Model):
    """What the fund started with and when, the days it can start again from, and the funds before it."""
    directional: float
    market_neutral: float
    total: float
    start: dt.date | None = Field(description='The first close the money counts from; null before any mark')
    reset_at: dt.datetime | None = Field(description='When the owner last started again; null if never')
    earliest: dt.date | None = Field(description='The first day any strategy has a forward result')
    latest: dt.date | None = Field(description='The latest close')
    earlier: list[EarlierFund] = Field(description='Newest first')


class OvernightVerdict(Model):
    status: Literal['ok', 'warn', 'bad']
    text: str = Field(description='"Safe to sleep" with its condition, or the one thing to fix tonight')


class OvernightCheck(Model):
    key: Literal['host', 'prices', 'strategies', 'limit', 'money', 'alerts']
    label: str
    status: Literal['ok', 'info', 'warn', 'bad']
    text: str
    fix: str | None = Field(description='What to do, when there is something to do')


class WorstNight(Model):
    """BTC repeating its worst day on record, on what the fund holds now: arithmetic, not a forecast."""
    loss: float | None = Field(description='USD; null when positions or BTC history are not known')
    share: float | None = Field(description='The loss over fund value, 0 to 1')
    room: float | None = Field(description='USD left before the drawdown limit')
    btc_move: float | None = Field(description='The BTC day used, as a fraction')
    text: str
    response: str = Field(description='What the traders do if it happens, and when')


class RecapEvent(Model):
    ts: dt.datetime
    kind: EventKind
    message: str


class OvernightRecap(Model):
    since: dt.datetime
    text: str
    events: list[RecapEvent] = Field(description='Newest first, at most 8')


class ValuePoint(Model):
    date: dt.date
    fund: float = Field(description='Fund value after costs and owner money, USD')
    btc: float | None = Field(description='The same starting value held in BTC, USD')


class FallPoint(Model):
    date: dt.date
    fall: float = Field(description='Below the fund\'s peak so far, 0 to 1')


class Overnight(Model):
    """GET /api/overnight: can the CEO go to sleep? A verdict, its checks, the worst plausible night, the last
    12 hours, and the fund's value and fall from peak for the charts."""
    at: dt.datetime
    as_of: dt.date | None
    verdict: OvernightVerdict
    checks: list[OvernightCheck]
    worst: WorstNight
    recap: OvernightRecap
    value: list[ValuePoint]
    drawdown: list[FallPoint]
    limit: float = Field(description='The fund\'s drawdown limit, 0 to 1')


class Alert(Model):
    id: int
    ts: dt.datetime
    level: Literal['warn', 'critical']
    indicator: IndicatorKey | None
    message: str
    cleared_at: dt.datetime | None


class Headline(Model):
    """GET /api/headline: the CEO's five numbers and the alerts that are open now."""
    as_of: dt.date | None
    indicators: list[Indicator]
    alerts: list[Alert]
    paper_note: str


DirectiveType = Literal['solvency', 'long_hold', 'max_gross_leverage', 'max_drawdown', 'symbol_ban', 'family_ban',
                        'cost_budget', 'note']
ScopeKind = Literal['fund', 'floor', 'trader', 'strategy', 'room']


class DirectiveIn(Model):
    """POST /api/directives: a new directive. It applies from the next decision point."""
    type: DirectiveType
    scope_kind: ScopeKind = 'fund'
    scope_id: str | None = None
    params: dict[str, Any] = {}
    reason: str = Field(description='The CEO\'s own words')
    expires_at: dt.datetime | None = None


class Directive(DirectiveIn):
    id: int
    issued_at: dt.datetime
    revoked_at: dt.datetime | None
    active: bool
    enforced: bool = Field(description='False for notes: shown to people and the assistant, not enforced')
    summary: str = Field(description='What it does, in words')


class DirectiveBreach(Model):
    id: int
    directive_id: int
    ts: dt.datetime
    message: str
    cleared_at: dt.datetime | None


class DirectiveState(Model):
    directives: list[Directive] = Field(description='Most recent first, revoked ones included')
    breaches: list[DirectiveBreach] = Field(description='Most recent first, at most 100')


# -- settings the owner changes in the app (settings_form.py) ----------------------------------------

SettingKind = Literal['money', 'number', 'integer', 'percent', 'boolean', 'choice', 'text', 'time']
SettingValue = bool | float | str


class SettingField(Model):
    key: str
    label: str
    help: str
    kind: SettingKind = Field(description='percent: 0 to 100; time: HH:MM, or empty')
    value: SettingValue
    suggested: SettingValue = Field(description='A sensible value to start from; it changes nothing until saved')
    min: float | None
    max: float | None
    step: float | None
    unit: str | None
    options: list[str] = Field(description='What a choice may be')
    restart: bool = Field(description='Takes effect when the app restarts')


class SettingGroup(Model):
    """One form."""
    key: str
    title: str
    help: str
    applies: str = Field(description='When a saved change takes effect')
    saved_at: dt.datetime | None = Field(description='Null: never saved here, so the .ini or its defaults hold')
    needs_restart: bool = Field(description='A saved change waits for a restart')
    fields: list[SettingField]


class SettingsState(Model):
    """GET /api/settings: the settings forms."""
    groups: list[SettingGroup]


class SettingsIn(Model):
    """POST /api/settings/{group}: the values to change; the others keep theirs."""
    values: dict[str, Any]


class GlossaryEntry(Model):
    key: str
    term: str
    definition: str
    formula: str | None
    unit: str | None


# -- page context and the assistant (docs/ceo-plan.md, work packages 22 and 23) ---------------------

NumberKind = Literal['forward_paper', 'backtest', 'estimate', 'real', 'config', 'count', 'simulated']


class PageNumber(Model):
    label: str
    value_text: str = Field(description='As the page shows it')
    value: float | None
    unit: str | None
    kind: NumberKind = Field(description='Where the number comes from: never mix paper and real')
    glossary: str | None = Field(description='Key of its glossary entry')


class PageEntity(Model):
    kind: str = Field(description='floor, strategy, trader, agent, trial, directive, alert, room...')
    id: str
    name: str
    link: str | None


class PageLink(Model):
    label: str
    href: str


class PageContext(Model):
    """What a page shows, for an LLM: published in the page as
    <script type="application/json" id="page-context"> and sent with each assistant question."""
    path: str
    title: str
    purpose: str
    as_of: str | None
    numbers: list[PageNumber]
    entities: list[PageEntity]
    links: list[PageLink]
    notes: list[str] = Field(description='Caveats the page states, e.g. paper vs real')


class AssistantTurn(Model):
    role: Literal['user', 'assistant']
    text: str


class AssistantRequest(Model):
    question: str = Field(min_length=1, max_length=4000)
    page: PageContext | None = None
    history: list[AssistantTurn] = Field([], max_length=20)


class ToolCallRecord(Model):
    name: str
    summary: str = Field(description='What was looked up, in words')
    ok: bool


class DirectiveProposal(Model):
    """A directive the assistant suggests. Nothing is issued until the CEO confirms it
    (POST /api/directives with `directive`)."""
    directive: DirectiveIn
    explanation: str


class TokenUsage(Model):
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cost_usd: float


class AssistantReply(Model):
    text: str
    tool_calls: list[ToolCallRecord]
    proposals: list[DirectiveProposal]
    usage: TokenUsage
    model: str
    stop: Literal['answered', 'refused', 'budget', 'error', 'limit']


class AssistantStatus(Model):
    enabled: bool
    reason: str | None = Field(description='Why it is off, in words')
    model: str | None
    budget_monthly_usd: float | None
    spent_30d_usd: float
    within_budget: bool


class ToolSpec(Model):
    """One app function an LLM may call (also served over MCP)."""
    name: str
    description: str
    input_schema: dict[str, Any]
    writes: bool = Field(description='True only for proposals that a person must confirm')


# -- simulations (sims/, docs/simulations.md): simulated money on made-up markets, never results of the fund

SimState = Literal['preparing', 'running', 'done', 'stopped', 'failed']
SimRunState = Literal['queued', 'running', 'done', 'stopped', 'failed']


class SimPlanIn(Model):
    """What to simulate. Every run is the whole fund on its own synthetic market."""
    runs: int = Field(20, ge=1, le=200)
    days: int = Field(365, ge=30, le=1095, description='Days each fund trades')
    randomness: float = Field(0.25, ge=0, le=1, description='Noise on top of the recorded prices, as a share of each coin\'s own volatility')
    agents_per_room: int = Field(6, ge=1, le=120)


class SimPlanOut(SimPlanIn):
    seed: int = Field(description='The same seed and settings give the same runs')


class SimCosts(Model):
    monthly: float = Field(description='Every monthly cost, with the owner\'s salary, USD')
    salary: float


class SimHistory(Model):
    """The recorded days the synthetic markets are drawn from."""
    first: dt.date
    last: dt.date
    coins: list[str]
    recorded_for_tests: bool = Field(description='True for the small test recording: mechanics only')


class SimPicks(Model):
    best: int
    typical: int
    worst: int


class SimOutcome(Model):
    """Every finished run together. The best of many is partly luck, so it never stands alone."""
    runs: int
    survived: int
    start_capital: float
    worst: float = Field(description='Money left at the end, USD: the lowest, 1 run in 10 below `low`, the middle run, 1 in 10 above `high`, the most')
    low: float
    typical: float
    high: float
    best: float
    made_money: int = Field(description='Runs whose trading ended above zero before costs')
    covered_costs: int = Field(description='Runs whose trading paid for the costs')
    beat_bitcoin: int = Field(description='Runs that ended with more than holding bitcoin and paying the same costs')
    typical_trading: float
    typical_costs: float
    typical_held_bitcoin: float
    top_up: float = Field(description='Extra money from the owner that keeps at least 9 runs in 10 open to the end')
    trials: int = Field(description='Configurations the agents tried, over all runs')
    picks: SimPicks


class SimBatch(Model):
    id: int
    created_at: dt.datetime
    state: SimState
    error: str | None
    plan: SimPlanOut
    costs: SimCosts
    history: SimHistory | None
    finished: int
    failed: int
    seconds_left: int | None
    outcome: SimOutcome | None


class Simulations(Model):
    enabled: bool
    busy: bool = False
    workers: int = 0
    max_workers: int = 1
    costs: SimCosts | None = None
    start_capital: float = 0.0
    defaults: SimPlanIn = SimPlanIn()
    batches: list[SimBatch] = []


class SimSummary(Model):
    """How one simulated fund ended. Simulated money, USD."""
    start_capital: float
    final: float
    survived: bool
    closed_on: dt.date | None
    days: int
    lowest: float
    highest: float
    trading: float = Field(description='Made or lost by trading, before costs')
    costs: float
    top_up: float = Field(description='What would have kept it open to the end; 0 when it lasted')
    held_bitcoin: float = Field(description='What holding bitcoin and paying the same costs would have left')
    trials: int
    graduates: int
    trades: int
    best_strategy: str | None
    seed: int
    seconds: float


class SimRun(Model):
    n: int
    state: SimRunState
    day: int
    trials: int
    graduates: int
    summary: SimSummary | None
    curve: list[tuple[int, float]] = Field(description='[day, money left], a sample of the days')
    error: str | None


class SimBatchDetail(SimBatch):
    runs: list[SimRun]


StudyState = Literal['preparing', 'training', 'simulating', 'done', 'stopped', 'failed']


class StudyPlanIn(Model):
    """Train the agents once on recorded history, then simulate this many funds with what they learned."""
    funds: int = Field(5000, ge=1, le=20000)
    days: int = Field(365, ge=30, le=1095, description='Days each fund trades')
    everyone: bool = Field(False, description='Also let in the best agents of each room that failed the gate; the live fund never does')
    retrain: bool = Field(False, description='Train new agents, even when agents trained under the same rules are there')


class StudyPlanOut(Model):
    funds: int
    days: int
    randomness: float
    agents_per_room: int
    generations: int
    everyone: bool


class StudyHistory(Model):
    """The recorded days: agents learn from `first` to `last`; funds trade on shuffled days from `held_first` to `held_last`."""
    first: dt.date
    last: dt.date
    held_first: dt.date
    held_last: dt.date
    coins: list[str]
    recorded_for_tests: bool


class StudyTraining(Model):
    agents: int
    share: float = Field(description='How much of the training is done, 0 to 1')
    tried: int
    tested: int = Field(description='Strategies sent to the final test')
    passed: int
    trained_at: dt.datetime | None


class Study(Model):
    id: int
    created_at: dt.datetime
    state: StudyState
    error: str | None
    plan: StudyPlanOut
    costs: SimCosts
    history: StudyHistory | None
    training: StudyTraining | None
    finished: int
    seconds_left: int | None
    outcome: SimOutcome | None


class Studies(Model):
    enabled: bool
    busy: bool = False
    funds: int = 5000
    max_funds: int = 20000
    costs: SimCosts | None = None
    start_capital: float = 0.0
    trained_at: dt.datetime | None = Field(None, description='When the agents a new study would use again were trained')
    studies: list[Study] = []


class StudyMade(Model):
    """Made or lost by trading over a fund's life, simulated USD, before the fund's costs."""
    average: float
    low: float = Field(description='1 fund in 10 made less')
    high: float = Field(description='1 fund in 10 made more')
    won: int = Field(description='Funds in which it made money')


class StudyMember(StudyMade):
    id: str
    name: str
    family: str
    agent: str | None = Field(description='The agent that found it; null for a strategy the fund started with')
    passed: bool = Field(description='False for an agent let in although it failed the gate')
    traded: int = Field(description='Funds in which a trader put money in it')


class StudyFloor(StudyMade):
    id: FloorName
    name: str
    other: float = Field(description='The average made outside the strategies: hedges and the cost of moving money')
    agents: list[StudyMember]


class StudySpend(Model):
    label: str
    average: float


class StudyLine(Model):
    pick: str
    n: int
    points: list[tuple[int, float]]


class StudyPayStep(Model):
    """A level of CEO pay a year. The first one is no pay: hosting and the other running costs only."""
    after_tax: float = Field(description='In the pay currency')
    before_tax: float = Field(description='In the pay currency, with the tax set in [pay]; an estimate, not tax advice')
    monthly_usd: float
    needed: float | None = Field(description="Money invested at which a typical fund's yearly gain covers the running costs and this "
                                             'pay, USD; null when the typical fund gains nothing')


class StudyPayRow(Model):
    invested: float
    funds: list[int] = Field(description='For each step: the funds that could pay it at the end')
    left: float = Field(description='Money left in the typical fund')


class StudyPay(Model):
    """Whether the simulated funds could pay their CEO, out of profit and a step at a time (sims/pay.py). Simulated money."""
    goal: float
    currency: str
    usd_rate: float
    funds: int = Field(description='0 for a study from before this was kept')
    days: int
    yearly_gain: float | None = Field(description='What the typical fund gained in a year before costs, as a fraction')
    running_monthly: float
    reserve_months: float = Field(description='Months of the new bill the profit must cover before pay goes up')
    steps: list[StudyPayStep]
    rows: list[StudyPayRow]


class StudyDetail(Study):
    floors: list[StudyFloor]
    spend: list[StudySpend] = Field(description='What the average fund paid for; adds up to its costs')
    band: list[tuple[int, float, float, float]] = Field(description='[day, money left: 1 in 10 below, the middle, 1 in 10 above]')
    lines: list[StudyLine] = Field(description='Money left by day in the best, typical and worst fund')


class StudyAgent(Model):
    id: str
    room: int
    family: str
    generations: int
    tried: int
    score: float | None = Field(description='Its best score on prices kept out of its lessons')
    tests: int
    outcome: Literal['passed', 'failed', 'training', 'replaced']
    why: str | None = Field(description='Why it failed the final test')


class SimFloor(Model):
    id: FloorName
    name: str
    equity: list[float]


class SimStrategy(Model):
    id: str
    name: str
    floor: FloorName
    family: str
    source: str
    agent: str | None
    symbols: list[str]
    joined: int
    states: list[tuple[int, str]]
    held: list[tuple[int, float, float]] = Field(description='[day, simulated dollars traders had in it, made that day]')
    made: float
    trades: int


class SimTrader(Model):
    id: str
    name: str
    floor: FloorName
    worth: list[float]


class SimAgent(Model):
    id: str
    room: str
    family: str
    born: int
    generations: list[tuple[int, float | None]] = Field(description='[day, best validation score so far]')
    ended: int | None
    outcome: str | None
    strategy: str | None


class SimRoom(Model):
    id: str
    name: str
    families: list[str]


class SimReplay(Model):
    """Everything one simulated fund did. Day 0 is the evening before trading starts; day d is the close of the d-th day."""
    batch: int
    n: int
    start: dt.date
    days: int
    closed: int | None = Field(description='The day the fund closed')
    close_level: float
    nav: list[float]
    nav_if_kept_open: list[float]
    costs: list[float]
    costs_monthly: SimCosts
    btc: list[float]
    btc_hours: list[float]
    hold: list[float]
    floors: list[SimFloor]
    strategies: list[SimStrategy]
    other_made: float = Field(description='Made by trading outside the strategies: hedges and trading costs of moving money')
    traders: list[SimTrader]
    trades: list[tuple[float, float | None, int, int, float, float | None]] = Field(
        description='[opened, closed (hours from the start), strategy index, side (1 long, -1 short, 0 size change), dollars, made]')
    trade_count: int
    agents: list[SimAgent]
    trials: list[int]
    graduates: list[int]
    rooms: list[SimRoom]
    drawn_from: list[dt.date] = Field(description='First and last recorded day the trading days were drawn from; no agent trained on them')
    events: list[tuple[int, str, str]] = Field(description='[day, kind, text]')
    summary: SimSummary
    outcome: SimOutcome
