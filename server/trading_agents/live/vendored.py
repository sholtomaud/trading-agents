"""The vendored engines (vendor/velez_research), imported under private names without touching sys.path.

`velez_gate` fixes its bar size from VELEZ_BAR when it is imported, as `paper.py` relies on. The
steppers only use what does not depend on it (`resample`, `regimes`, the network constants), so it
is imported once with VELEZ_BAR=1h, the hourly candidate's bar, and the environment is put back.
"""
from __future__ import annotations

import importlib.util
import os
import sys

from ..config import REPO_ROOT

VENDOR = os.path.join(REPO_ROOT, 'vendor', 'velez_research')


def _load(name: str, path: str):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        del sys.modules[name]
        raise
    return mod


def carry():
    """vendor/velez_research/carry/carry.py (costs and fees)."""
    return _load('_vendored_carry', os.path.join(VENDOR, 'carry', 'carry.py'))


def velez_gate():
    """vendor/velez_research/realdata/velez_gate.py, imported with VELEZ_BAR=1h."""
    if '_vendored_velez_gate' in sys.modules:
        return sys.modules['_vendored_velez_gate']
    old = os.environ.get('VELEZ_BAR')
    os.environ['VELEZ_BAR'] = '1h'
    try:
        return _load('_vendored_velez_gate', os.path.join(VENDOR, 'realdata', 'velez_gate.py'))
    finally:
        if old is None:
            del os.environ['VELEZ_BAR']
        else:
            os.environ['VELEZ_BAR'] = old
