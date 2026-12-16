"""Incremental (step-by-step) versions of the vendored engines, with their state in SQLite.

Each stepper consumes one input at a time and returns the changes it caused (`mark` and `trade`
dicts, shaped like the stream messages in docs/schema-v0.md):

    VelezGateStepper   one bar of `candidate['bar']` (see velez_gate_step.hourly_inputs)
    TrendStepper       one complete UTC day: (t_ms of its last 5m bar, close)
    CarryStepper       one complete UTC day of spot and perp closes and funding per coin

and gives `marks()`, `trades()`, `position()` (intraday state) and `to_run()`, the velez-run/v1
document the batch engine writes from the same data. `to_state()` and `from_state()` round-trip
through `LiveStore`.
"""
from __future__ import annotations

from . import carry_step, trend_step, velez_gate_step
from .carry_step import CarryStepper
from .state import LiveStore
from .trend_step import TrendStepper
from .velez_gate_step import LateInput, VelezGateStepper

STEPPERS = {'velez_gate': VelezGateStepper, 'trend': TrendStepper, 'carry': CarryStepper}

__all__ = ['STEPPERS', 'CarryStepper', 'LateInput', 'LiveStore', 'TrendStepper', 'VelezGateStepper',
           'carry_step', 'open_stepper', 'trend_step', 'velez_gate_step']


def open_stepper(store: LiveStore, trial_id: str, candidate: dict):
    """The trial's stepper, resumed from `store` if it was saved there, else new (feed it history first)."""
    engine = candidate.get('engine')
    cls = STEPPERS.get(engine)
    if cls is None:
        raise ValueError(f'{trial_id}: no step-by-step engine for {engine!r}')
    state = store.load_state(engine, trial_id)
    return cls(trial_id, candidate) if state is None else cls.from_state(candidate, state)
