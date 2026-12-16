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
                    'funding_published', 'halted', 'resumed', 'error']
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


# ---------------------------------------------------------------- stream payloads

class SnapshotData(Model):
    server_id: str
    status: Status
    trials: list[Trial]
    events: list[Event]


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


STREAM_MESSAGES: tuple[type[_Envelope], ...] = (
    SnapshotMessage, MarkMessage, TradeMessage, TrialMessage, EventMessage, PriceMessage, StatusMessage,
    HeartbeatMessage)

StreamMessage = Annotated[Union[SnapshotMessage, MarkMessage, TradeMessage, TrialMessage, EventMessage,
                                PriceMessage, StatusMessage, HeartbeatMessage], Field(discriminator='type')]

MESSAGE_BY_TYPE: dict[str, type[_Envelope]] = {m.model_fields['type'].default: m for m in STREAM_MESSAGES}


def message(type_: str, seq: int, ts: dt.datetime, data: Any) -> _Envelope:
    """Build a stream envelope of the given type."""
    return MESSAGE_BY_TYPE[type_](seq=seq, ts=ts, data=data)
