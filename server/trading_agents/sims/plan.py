"""What one batch of simulations is asked to do. Plain numbers, checked, and JSON both ways."""
from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass

MAX_RUNS = 200


@dataclass(frozen=True)
class SimPlan:
    runs: int = 20
    days: int = 365                # days the fund trades
    randomness: float = 0.25       # noise laid over the recorded days, as a share of each coin's own volatility
    agents_per_room: int = 6
    generation_days: int = 7       # each agent has one generation of its search this often
    seed: int = 0
    # The synthetic past the agents learn from, before the first trading day.
    warmup_days: int = 240         # indicators only (the trend family needs 230 days)
    train_days: int = 365
    validation_days: int = 270
    test_days: int = 420
    block_days: int = 20           # mean length of a stretch of recorded days kept in order
    holdout: float = 0.3           # share of the recorded days kept for trading, never seen in training

    def __post_init__(self):
        def need(ok, text):
            if not ok:
                raise ValueError(text)
        for f in dataclasses.fields(self):
            v = getattr(self, f.name)
            need(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v), f'{f.name}: enter a number')
        need(1 <= self.runs <= MAX_RUNS, f'runs: enter 1 to {MAX_RUNS}')
        need(30 <= self.days <= 1095, 'days: enter 30 to 1,095')
        need(0 <= self.randomness <= 1, 'randomness: enter 0 to 1')
        need(1 <= self.agents_per_room <= 120, 'agents_per_room: enter 1 to 120')
        need(1 <= self.generation_days <= 90, 'generation_days: enter 1 to 90')
        need(self.warmup_days >= 235, 'warmup_days: at least 235, for the trend family')
        need(min(self.train_days, self.validation_days, self.test_days) >= 30, 'each training window needs 30 days')
        need(self.block_days >= 1, 'block_days: at least 1')
        need(0.05 <= self.holdout <= 0.8, 'holdout: enter 0.05 to 0.8')

    @property
    def pre_days(self) -> int:
        return self.warmup_days + self.train_days + self.validation_days + self.test_days

    def as_dict(self) -> dict:
        return dataclasses.asdict(self)
