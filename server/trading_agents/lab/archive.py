"""The diversity archive's geometry (docs/rooms-plan.md, "How an agent learns", item 5).

A room keeps a MAP-Elites grid over the four behaviour descriptors (`methods.BEHAVIOUR_LABELS`:
holding time, turnover, net exposure, long share, each in [0, 1]), `bins` per axis. A cell holds
the room's best candidate with that behaviour, by train Sharpe. A candidate whose cell is still
empty earns a novelty bonus on its fitness, so agents are pulled towards behaviour the room has
not tried instead of all converging on one idea. The bonus only steers the search on the train
window; validation and the test window never see it.
"""
from __future__ import annotations

import math
from typing import Iterable


def cell(behaviour: Iterable[float], bins: int) -> str:
    out = []
    for v in behaviour:
        v = float(v) if v is not None and math.isfinite(v) else 0.5
        out.append(str(min(bins - 1, max(0, int(v * bins)))))
    return '-'.join(out)


def novelty(behaviour: Iterable[float], filled: set[str] | frozenset[str], bins: int) -> float:
    """1 when the candidate's cell is empty, else 0."""
    return 0.0 if cell(behaviour, bins) in filled else 1.0


def score(train_sharpe: float | None, novel: float, weight: float) -> float:
    """Selection fitness: train Sharpe (annualised) plus the novelty bonus."""
    if train_sharpe is None or not math.isfinite(train_sharpe):
        return float('-inf')
    return float(train_sharpe) + weight * novel
