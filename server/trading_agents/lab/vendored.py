"""The vendored engines and report (vendor/velez_research) for the lab, imported without touching sys.path.

`velez_gate` comes from `live.vendored`, imported once with VELEZ_BAR=1h. `trend_gate` and
`paper_carry` add their own directory to sys.path and import their siblings by plain name, as they
do in velez-agent; that is left as it is and sys.path is put back afterwards.
"""
from __future__ import annotations

import os
import sys
import threading

from ..live.vendored import VENDOR, _load
from ..live.vendored import velez_gate  # noqa: F401  (re-exported)

_LOCK = threading.Lock()


def _load_script(name: str, path: str):
    with _LOCK:
        if name in sys.modules:
            return sys.modules[name]
        saved = list(sys.path)
        try:
            return _load(name, path)
        finally:
            sys.path[:] = saved


def report():
    """vendor/velez_research/report/velez_report.py (Sharpe, drawdown, deflated Sharpe)."""
    return _load_script('_vendored_velez_report', os.path.join(VENDOR, 'report', 'velez_report.py'))


def trend_gate():
    """vendor/velez_research/realdata/trend_gate.py."""
    return _load_script('_vendored_trend_gate', os.path.join(VENDOR, 'realdata', 'trend_gate.py'))


def paper_carry():
    """vendor/velez_research/carry/paper_carry.py (imports carry.py and carry_data.py by plain name)."""
    return _load_script('_vendored_paper_carry', os.path.join(VENDOR, 'carry', 'paper_carry.py'))


def path(*parts: str) -> str:
    return os.path.join(VENDOR, *parts)
