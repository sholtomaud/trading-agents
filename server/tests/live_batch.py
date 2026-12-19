"""Batch oracle on the vendored synthetic market, run in its own process.

    python -I live_batch.py <out_dir>

Writes <out_dir>/data/{btcusdt_5m,ethusdt_5m,btcusdt_funding}.npy (from the vendored
`synthetic_market`) and <out_dir>/runs.json: the vendored batch engines' velez-run/v1
documents for several candidates, replayed exactly as realdata/paper.py `run_one` does
(whole days only; incomplete last day dropped). velez_gate reads VELEZ_BAR at import,
which is why this is a separate process.
"""
import datetime as dt
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
VENDOR = os.path.join(ROOT, 'vendor', 'velez_research')
OUT = sys.argv[1]
DATA = os.path.join(OUT, 'data')

sys.path[:0] = [os.path.join(VENDOR, 'tests'), os.path.join(VENDOR, 'realdata')]
import test_research  # noqa: E402  (sets VELEZ_BAR=1h and a temp VELEZ_RESEARCH_DATA)

shutil.rmtree(test_research.TMP, ignore_errors=True)
os.environ['VELEZ_RESEARCH_DATA'] = DATA
os.environ['VELEZ_BAR'] = '1h'
test_research.synthetic_market()

import numpy as np  # noqa: E402
import velez_gate as v  # noqa: E402
import trend_gate as tg  # noqa: E402

DAY_MS = 86_400_000


def load(name):
    with open(os.path.join(VENDOR, 'realdata', 'candidates', name), encoding='utf-8') as f:
        return json.load(f)


def day(ms):
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).date().isoformat()


def describe(c):
    return f"Frozen on {c['frozen_on']}; every day shown came after that. {c['why']}"


runs = []
rng = np.random.default_rng(7)

# velez_gate, 1h, 5x: the frozen genome and random ones (which trade far more often).
hourly = load('hourly_5x.json')
T, C, REG, X, _, _ = v.prepare(hourly['features'])
start_ms = int(T[0]) // DAY_MS * DAY_MS + 330 * DAY_MS
genomes = [hourly['genome']] + [list(map(float, rng.normal(0, 1, v.genome_len(X.shape[1])))) for _ in range(3)]
for i, g in enumerate(genomes):
    c = dict(hourly, genome=g, trial_start=day(start_ms), name=f"{hourly['name']} #{i}")
    a = int(np.searchsorted(T, start_ms))
    b = a + (len(C) - a) // v.DAY * v.DAY
    run = v.to_run(c['genome'], T, C, REG, X, a, b, c['fee'], c['slip'], c['lev'], c['name'], describe(c), 'forward',
                   dict(features=c['features'], frozen_on=c['frozen_on']), None)
    run['trial'] = dict(start=c['trial_start'], planned_days=c['trial_days'], frozen_on=c['frozen_on'])
    runs.append(dict(engine='velez_gate', candidate=c, run=run))

# trend, 1d.
trend = load('trend_1d.json')
tg.DATA = DATA
T, C = tg.daily()
if T[-1] % DAY_MS < 86_100_000:
    T, C = T[:-1], C[:-1]
start_ms = int(T[0]) // DAY_MS * DAY_MS + 260 * DAY_MS
genomes = [trend['genome']] + [list(map(float, rng.normal(0, 1, tg.GL))) for _ in range(4)]
for i, g in enumerate(genomes):
    c = dict(trend, genome=g, trial_start=day(start_ms), name=f"{trend['name']} #{i}")
    a = int(np.searchsorted(T, start_ms))
    run = tg.to_run(c['genome'], T, C, a, len(C) - 1, c['name'], describe(c), 'forward', None, fee=c['fee'])
    run['trial'] = dict(start=c['trial_start'], planned_days=c['trial_days'], frozen_on=c['frozen_on'])
    runs.append(dict(engine='trend', candidate=c, run=run))

with open(os.path.join(OUT, 'runs.json'), 'w', encoding='utf-8') as f:
    json.dump(runs, f)
