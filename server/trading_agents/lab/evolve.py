"""Architecture-level selection: which method family a room's next agent is.

Inside a family an agent evolves its parameters (and, for `neuro`, its network's topology). This
module adds the level above: with `[lab] family_selection = adaptive`, a room draws the family of
each new agent (one that replaces a retired or graduated agent) with weights that follow how well
that family's agents have done, so the room's mix of architectures evolves too.

    evidence   every agent of the room with a validation score, retired and graduated included:
               its best validation Sharpe clipped to [-3, 3], plus GRADUATE_BONUS if it graduated
    score      sum of evidence / (n + PRIOR_AGENTS): shrunk toward 0 (neutral) while n is small,
               so one lucky agent cannot take over a room
    weight     explore / families + (1 - explore) x softmax(score / temperature)

The `explore` floor keeps every allowed family in play, so a family that started badly can come
back once the market changes. A family barred by a directive gets no weight. Validation scores
only: the test window is never read here, so architecture selection does not spend the gate's
one look at the test window.
"""
from __future__ import annotations

import math
from typing import Iterable

import numpy as np

CLIP = 3.0
GRADUATE_BONUS = 1.0
PRIOR_AGENTS = 3


def family_weights(families: Iterable[str], agents: Iterable, *, explore: float, temperature: float,
                   barred: Iterable[str] = (), scores: dict[str, float] | None = None) -> dict[str, float]:
    """{family: probability} over `families` minus `barred`; {} when every family is barred.

    `scores` ({agent id: validation score}) replaces an agent's best validation Sharpe where it has an
    entry, e.g. the median of its generations' validation Sharpes (`[lab] family_evidence = median`)."""
    barred = set(barred)
    allowed = [f for f in dict.fromkeys(families) if f not in barred]
    if not allowed:
        return {}
    sums = {f: 0.0 for f in allowed}
    counts = {f: 0 for f in allowed}
    for a in agents:
        v = scores.get(a.id, a.best_validation) if scores is not None else a.best_validation
        if a.family not in sums or v is None or not math.isfinite(v):
            continue
        x = max(-CLIP, min(CLIP, float(v)))
        sums[a.family] += x + (GRADUATE_BONUS if a.state == 'graduated' else 0.0)
        counts[a.family] += 1
    scores = np.array([sums[f] / (counts[f] + PRIOR_AGENTS) for f in allowed])
    z = np.exp((scores - scores.max()) / temperature)
    p = explore / len(allowed) + (1 - explore) * z / z.sum()
    out = {f: float(x) for f, x in zip(allowed, p)}
    out.update({f: 0.0 for f in barred if f in set(families)})
    return out


def choose(weights: dict[str, float], rng: np.random.Generator) -> str:
    """A family drawn with `weights` (insertion order fixes the draw, so it is deterministic per seed)."""
    names = [f for f, w in weights.items() if w > 0]
    p = np.array([weights[f] for f in names])
    return names[int(rng.choice(len(names), p=p / p.sum()))]
