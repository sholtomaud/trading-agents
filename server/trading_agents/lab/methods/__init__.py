"""Method families as plug-ins (docs/rooms-plan.md, "How an agent learns", item 5).

    from trading_agents.lab import methods
    m = methods.get('trend', universe=('BTCUSDT',))

REGISTRY maps a family name to its class; `get` makes an instance for a symbol universe.
"""
from __future__ import annotations

from .base import BEHAVIOUR_LABELS, Evaluation, MarketData, Method, Needs
from .breakout import Breakout
from .carry import Carry
from .mean_reversion import MeanReversion
from .neuro import Neuro
from .trend import Trend
from .velez_gate import VelezGate

REGISTRY: dict[str, type[Method]] = {cls.family: cls for cls in (VelezGate, Trend, Carry, MeanReversion, Breakout, Neuro)}


def get(family: str, universe=('BTCUSDT',)) -> Method:
    try:
        cls = REGISTRY[family]
    except KeyError:
        raise KeyError(f'no method family {family!r}; known: {sorted(REGISTRY)}') from None
    return cls(universe)


__all__ = ['BEHAVIOUR_LABELS', 'REGISTRY', 'Evaluation', 'MarketData', 'Method', 'Needs', 'get']
