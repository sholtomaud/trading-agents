#!/usr/bin/env python3
"""Slow trend design through the real-data gate.

Daily bars, BTC or cash, no leverage. A trend score from 10/20/50/100/200-day returns
(evolved weights) sets the exposure, scaled down when 30-day volatility is above an
evolved target. A rebalance band limits trading. The decision is made at the day's close
and earns the next day's return. Costs: fee + slippage per side on traded notional.

    python trend_gate.py run       # evolve on train, pick on validation, score once on test
"""
import json, os, sys, time
import numpy as np
from numba import njit, prange

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from velez_gate import DATA, OUT, GATE, SYMBOL, iso_day   # noqa: E402

COST = 0.001 + 0.0005
GL = 9  # 5 lookback weights, threshold, steepness, vol target, rebalance band
WARMUP = 230

def daily(sym=None):
    a = np.load(os.path.join(DATA, f'{(sym or SYMBOL).lower()}_5m.npy'))
    day = (a[:, 0] // 86_400_000).astype(np.int64)
    last = np.r_[np.nonzero(np.diff(day))[0], len(day) - 1]
    return np.ascontiguousarray(a[last, 0]), np.ascontiguousarray(a[last, 4])

@njit
def _sim(g, c, a, b, fee, log):
    w = g[:5]; th = np.tanh(g[5]) * 0.5; k = 2 + 18 / (1 + np.exp(-g[6]))
    tv = 0.2 + 0.8 / (1 + np.exp(-g[7])); band = 0.05 + 0.45 / (1 + np.exp(-g[8]))
    lbs = np.array([10, 20, 50, 100, 200])
    eq = 1.0; pos = 0.0; trades = 0; turnover = 0.0
    out = np.empty(b - a + 1); out[0] = 1.0
    tl = np.full((b - a if log else 1, 4), np.nan)   # day index, new exposure, traded fraction, fee fraction
    for t in range(a, b):
        s = 0.0
        for i in range(5):
            s += w[i] * np.tanh((c[t] / c[t - lbs[i]] - 1) * 5)
        s /= (np.abs(w).sum() + 1e-9)
        raw = 1 / (1 + np.exp(-k * (s - th)))
        m = 0.0; v = 0.0
        for j in range(t - 29, t + 1):
            r = np.log(c[j] / c[j - 1]); m += r; v += r * r
        m /= 30; vol = np.sqrt(max(v / 30 - m * m, 1e-12) * 365)
        target = min(1.0, raw * min(1.0, tv / vol))
        if abs(target - pos) > band:
            cost = eq * abs(target - pos) * fee
            if log:
                tl[trades, 0] = t; tl[trades, 1] = target; tl[trades, 2] = abs(target - pos) * eq; tl[trades, 3] = cost
            eq -= cost
            turnover += abs(target - pos); trades += 1; pos = target
        if t + 1 < len(c):
            eq *= 1 + pos * (c[t + 1] / c[t] - 1)
        out[t - a + 1] = eq
    return out, trades, turnover, tl[:trades] if log else tl[:0]

@njit
def sharpe(eq):
    r = eq[1:] / eq[:-1] - 1
    sd = r.std()
    return 0.0 if sd == 0 else r.mean() / sd * np.sqrt(365.0)

@njit(parallel=True)
def fit_pop(pop, c, a, b, fee):
    f = np.empty(pop.shape[0])
    for i in prange(pop.shape[0]):
        eq, n, _, _ = _sim(pop[i], c, a, b, fee, False)
        f[i] = sharpe(eq) if n > 0 else -0.5
    return f

def stats(eq, n):
    yrs = (len(eq) - 1) / 365
    return dict(sharpe=round(float(sharpe(eq)), 2), total_return=round(float(eq[-1] / eq[0] - 1), 3),
                cagr=round(float((eq[-1] / eq[0]) ** (1 / yrs) - 1), 3),
                max_dd=round(float(1 - (eq / np.maximum.accumulate(eq)).min()), 3), trades=int(n))

def to_run(genome, T, C, a, b, strategy, description, window_kind, trials=None, fee=COST):
    """velez-run/v1 dict for bars [a, b). Point i is the close of day a+i; the last point is
    the close of day b, after holding the exposure decided at day b-1."""
    g = np.asarray(genome, dtype=np.float64)
    b = min(b, len(C) - 1)
    eq, n, _, tl = _sim(g, C, a, b, fee, True)
    cap = 10000.0
    dates = [iso_day(T[a + i]) for i in range(len(eq))]
    trades = [dict(entry_time=iso_day(T[int(r[0])]) + 'T23:59:59Z', exit_time=None, side='long',
                   entry_price=round(float(C[int(r[0])]), 2), exit_price=None,
                   notional=round(float(r[2] * cap), 2), fee=round(float(r[3] * cap), 2), pnl=None,
                   exposure_after=round(float(r[1]), 3)) for r in tl]
    return {'schema': 'velez-run/v1', 'strategy': strategy, 'description': description,
            'config': dict(design='trend + volatility target, BTC or cash', bar='1d', fee=fee, lev=1),
            'window': {'kind': window_kind, 'start': dates[0], 'end': dates[-1]}, 'start_capital': cap,
            'equity': [[d, round(float(v * cap), 2)] for d, v in zip(dates, eq)],
            'benchmark': {'name': 'BTC buy-and-hold',
                          'equity': [[iso_day(T[a + i]), round(cap * float(C[a + i] / C[a]), 2)] for i in range(len(eq))]},
            'trades': trades, 'trials': trials}

def run_gate(pop_size=150, gens=60, seeds=3):
    T, C = daily(); N = len(C)
    sp = dict(train=(WARMUP, int(N * 0.6)), val=(int(N * 0.6), int(N * 0.8)), test=(int(N * 0.8), N - 1))
    cands = []; t0 = time.time()
    for seed in range(seeds):
        rng = np.random.default_rng(seed); pop = rng.normal(0, 1, (pop_size, GL))
        for _ in range(gens):
            f = fit_pop(pop, C, *sp['train'], COST); o = np.argsort(-f)
            cands.append(pop[o[:5]].copy())
            kids = [pop[i].copy() for i in o[:15]]
            while len(kids) < pop_size:
                i, j = rng.integers(0, pop_size, 2); p1 = pop[i] if f[i] > f[j] else pop[j]
                i, j = rng.integers(0, pop_size, 2); p2 = pop[i] if f[i] > f[j] else pop[j]
                kk = np.where(rng.random(GL) < 0.5, p1, p2)
                kids.append(kk + (rng.random(GL) < 0.2) * rng.normal(0, 0.3, GL))
            pop = np.array(kids)
    cands = np.concatenate(cands)
    best = cands[int(np.argmax(fit_pop(cands, C, *sp['val'], COST)))]
    res = dict(design='trend', splits={k: (iso_day(T[x]), iso_day(T[y])) for k, (x, y) in sp.items()},
               trials=pop_size * gens * seeds)
    for k, (x, y) in sp.items():
        eq, n, _, _ = _sim(best, C, x, y, COST, False)
        res[k] = dict(strategy=stats(eq, n), buy_and_hold=stats(C[x:y + 1] / C[x], 1))
    te = res['test']
    checks = dict(sharpe=te['strategy']['sharpe'] >= GATE['min_test_sharpe'],
                  trades=te['strategy']['trades'] >= GATE['min_test_trades'],
                  beats_buy_and_hold=te['strategy']['total_return'] > te['buy_and_hold']['total_return'])
    res['gate'] = dict(criteria=GATE, checks=checks, passed=all(checks.values()))
    res['genome'] = [float(v) for v in best]
    res['minutes'] = round((time.time() - t0) / 60, 1)
    os.makedirs(OUT, exist_ok=True)
    json.dump(res, open(os.path.join(OUT, 'gate_trend_1d.json'), 'w'), indent=1)
    x, y = sp['test']
    run_file = os.path.join(OUT, 'run_trend_1d_test.json')
    json.dump(to_run(best, T, C, x, y, 'trend 1d (BTC or cash)',
                     'Genome chosen on validation, scored once on the untouched test window.', 'test',
                     res['trials']), open(run_file, 'w'))
    print(json.dumps({k: res[k] for k in ('splits', 'trials', 'train', 'val', 'test', 'gate')}, indent=1))
    print(('PASS' if res['gate']['passed'] else 'FAIL') + f' — trend — run file: {run_file}')

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'run':
        run_gate()
    else:
        print(__doc__)
