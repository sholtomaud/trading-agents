"""Run the frozen candidates through the vendored engines, one process per candidate.

Directional candidates (`velez_gate`, `trend`) run as `paper.py one`, exactly as `paper.py run` and
`tools/fixtures.py replay_all` do: the bar size is fixed when velez_gate is imported, so each needs a
fresh interpreter. Carry candidates run `paper_carry.replay` in carry_replay.py on the market's daily
series. The processes run in parallel. Each returns the velez-run/v1 document as the engine wrote it,
or None while the trial has fewer than two complete days.
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile

from . import trials as T
from .market import CARRY_DIR, PAPER, MarketData

CARRY_REPLAY = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'carry_replay.py')
TIMEOUT = 1800


class EngineError(Exception):
    """A vendored engine exited with an error."""


def _argv(tid: str, path: str, engine: str, data: MarketData, tmp: str, out: str) -> list[str]:
    if engine == 'carry':
        series = os.path.join(tmp, 'carry_series.json')
        today = (data.day + dt.timedelta(days=1)).isoformat()  # paper_carry replays the days before `today`
        return [sys.executable, '-I', CARRY_REPLAY, CARRY_DIR, path, series, today, os.path.join(out, f'forward_{tid}.json')]
    return [sys.executable, '-I', PAPER, 'one', path, '--out', out]


def replay(data: MarketData, candidates: dict[str, str] | None = None) -> dict[str, bytes | None]:
    """{trial id: run document bytes or None} for each candidate ({id: candidate file}, default all)."""
    files = T.candidate_files() if candidates is None else candidates
    with tempfile.TemporaryDirectory(prefix='ta-replay-') as tmp:
        inputs = os.path.join(tmp, 'data')
        data.write_npy(inputs)
        with open(os.path.join(tmp, 'carry_series.json'), 'w', encoding='utf-8') as f:
            json.dump({'series': data.carry}, f)
        env = dict(os.environ, VELEZ_PAPER_DATA=inputs)

        def one(tid: str, path: str) -> bytes | None:
            with open(path, encoding='utf-8') as f:
                cand = json.load(f)
            engine = cand['engine']
            if engine == 'carry' and data.day < dt.date.fromisoformat(cand['trial_start']):
                return None  # paper_carry needs the closes of the day before the start; nothing to mark yet
            out = os.path.join(tmp, 'out', tid)
            os.makedirs(out)
            proc = subprocess.run(_argv(tid, path, engine, data, tmp, out), env=env, capture_output=True, text=True,
                                  timeout=TIMEOUT)
            if proc.returncode:
                tail = proc.stderr.strip().splitlines()[-1:] or ['no output']
                raise EngineError(f'{tid} ({engine}) exited {proc.returncode}: {tail[0]}')
            dest = os.path.join(out, f'forward_{tid}.json')
            if not os.path.exists(dest):
                return None
            with open(dest, 'rb') as f:
                return f.read()

        with concurrent.futures.ThreadPoolExecutor(max(1, len(files))) as pool:
            futures = {tid: pool.submit(one, tid, path) for tid, path in files.items()}
            return {tid: fut.result() for tid, fut in sorted(futures.items())}
