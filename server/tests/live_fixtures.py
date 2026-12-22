"""Inputs for the incremental-engine tests: the recorded fixtures, golden files and a batch oracle."""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile

import numpy as np

from trading_agents.config import REPO_ROOT

MARKET = os.path.join(REPO_ROOT, 'fixtures', 'market')
GOLDEN = os.path.join(REPO_ROOT, 'fixtures', 'golden')
VENDOR = os.path.join(REPO_ROOT, 'vendor', 'velez_research')
REALDATA_CANDIDATES = os.path.join(VENDOR, 'realdata', 'candidates')
CARRY_CANDIDATES = os.path.join(VENDOR, 'carry', 'candidates')
BATCH_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'live_batch.py')


def golden(trial_id):
    with open(os.path.join(GOLDEN, f'forward_{trial_id}.json'), encoding='utf-8') as f:
        return json.load(f)


def candidate(trial_id):
    for d in (REALDATA_CANDIDATES, CARRY_CANDIDATES):
        p = os.path.join(d, f'{trial_id}.json')
        if os.path.exists(p):
            with open(p, encoding='utf-8') as f:
                return json.load(f)
    raise KeyError(trial_id)


def market_arrays():
    """btc, eth: 5m bars (t, o, h, l, c, v, taker_buy_v); funding: (t, rate)."""
    z = np.load(os.path.join(MARKET, 'velez_5m.npz'))
    return z['btc'], z['eth'], z['funding']


def cutoff():
    with open(os.path.join(MARKET, 'manifest.json'), encoding='utf-8') as f:
        return dt.date.fromisoformat(json.load(f)['cutoff'])


def carry_series():
    with open(os.path.join(MARKET, 'carry_series.json'), encoding='utf-8') as f:
        return json.load(f)['series']


_SYNTH = {}


def synthetic_batch():
    """The vendored synthetic market and the vendored batch engines' runs on it, computed once.

    Runs in a subprocess (tests/live_batch.py) because velez_gate fixes its bar size from
    VELEZ_BAR at import, as paper.py does. Returns {'btc', 'eth', 'funding', 'runs'}.
    """
    if not _SYNTH:
        tmp = tempfile.mkdtemp(prefix='ta-live-synth-')
        subprocess.run([sys.executable, '-I', BATCH_SCRIPT, tmp], check=True, cwd=tmp)
        with open(os.path.join(tmp, 'runs.json'), encoding='utf-8') as f:
            runs = json.load(f)
        data = os.path.join(tmp, 'data')
        _SYNTH.update(btc=np.load(os.path.join(data, 'btcusdt_5m.npy')),
                      eth=np.load(os.path.join(data, 'ethusdt_5m.npy')),
                      funding=np.load(os.path.join(data, 'btcusdt_funding.npy')), runs=runs)
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    return _SYNTH
