"""Method families as plug-ins (docs/rooms-plan.md, "How an agent learns", item 5).

    from trading_agents.lab import methods
    m = methods.get('trend', universe=('BTCUSDT',))

REGISTRY maps a family name to its class; `get` makes an instance for a symbol universe.
"""
from __future__ import annotations

import importlib
import logging
import os

from .base import BEHAVIOUR_LABELS, Evaluation, MarketData, Method, Needs
from .breakout import Breakout
from .carry import Carry
from .explorer import Explorer
from .intraday import INTERVALS as MINUTE_INTERVALS
from .lead_lag import LeadLag
from .mean_reversion import MeanReversion
from .minute_breakout import MinuteBreakout
from .minute_reversal import MinuteReversal
from .neuro import Neuro
from .trend import Trend
from .velez_gate import VelezGate

BUILTIN: dict[str, type[Method]] = {cls.family: cls for cls in (
    VelezGate, Trend, Carry, MeanReversion, Breakout, Neuro, MinuteReversal, MinuteBreakout, LeadLag,
    Explorer)}
AUTHORED_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'authored')

log = logging.getLogger(__name__)


def authored_names() -> list[str]:
    """Module names in authored/ (one family each), without importing them."""
    if not os.path.isdir(AUTHORED_DIR):
        return []
    return sorted(f[:-3] for f in os.listdir(AUTHORED_DIR) if f.endswith('.py') and not f.startswith('_'))


def discover() -> dict[str, type[Method]]:
    """The built-in families plus every family in authored/ (lab/author.py). A module that fails to import,
    or whose family clashes with one already known, is logged and left out."""
    out = dict(BUILTIN)
    for name in authored_names():
        try:
            mod = importlib.import_module(f'{__name__}.authored.{name}')
        except Exception:  # noqa: BLE001 - one broken authored module must not stop the lab
            log.exception('authored family %s failed to import; skipped', name)
            continue
        for obj in vars(mod).values():
            if isinstance(obj, type) and issubclass(obj, Method) and obj.__module__ == mod.__name__ and obj.family:
                if obj.family in out:
                    log.warning('authored family %s clashes with a known family; skipped', obj.family)
                else:
                    out[obj.family] = obj
    return out


REGISTRY: dict[str, type[Method]] = discover()


def get(family: str, universe=('BTCUSDT',)) -> Method:
    try:
        cls = REGISTRY[family]
    except KeyError:
        raise KeyError(f'no method family {family!r}; known: {sorted(REGISTRY)}') from None
    return cls(universe)


__all__ = ['BEHAVIOUR_LABELS', 'BUILTIN', 'MINUTE_INTERVALS', 'REGISTRY', 'authored_names', 'discover', 'Evaluation', 'MarketData', 'Method', 'Needs', 'get']
