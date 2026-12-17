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
                    'funding_published', 'halted', 'resumed', 'error', 'risk_breach', 'risk_cleared']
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


STREAM_MESSAGES: tuple[type[_Envelope], ...] = (
    SnapshotMessage, MarkMessage, TradeMessage, TrialMessage, EventMessage, PriceMessage, StatusMessage,
    HeartbeatMessage)

StreamMessage = Annotated[Union[SnapshotMessage, MarkMessage, TradeMessage, TrialMessage, EventMessage,
                                PriceMessage, StatusMessage, HeartbeatMessage], Field(discriminator='type')]

MESSAGE_BY_TYPE: dict[str, type[_Envelope]] = {m.model_fields['type'].default: m for m in STREAM_MESSAGES}


def message(type_: str, seq: int, ts: dt.datetime, data: Any) -> _Envelope:
    """Build a stream envelope of the given type."""
    return MESSAGE_BY_TYPE[type_](seq=seq, ts=ts, data=data)
