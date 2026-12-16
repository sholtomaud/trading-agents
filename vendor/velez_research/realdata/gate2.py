#!/usr/bin/env python3
"""Gate v2: rolling walk-forward across regimes, corrected for how many designs were tried.

Gate v1 used one 60/20/20 split, so one lucky (or unlucky) test window decided everything.
Gate v2 refits the strategy many times, each time on earlier data only, and stitches the
out-of-sample test windows together:

    fold 1: [ train ........ ][ val ][ test ]
    fold 2:        [ train ........ ][ val ][ test ]
    fold 3:               [ train ........ ][ val ][ test ]   ... until the data ends

In every fold the search runs on train only, the champion is picked on validation only,
and the test window is scored once. Test windows never overlap, so the stitched record is
entirely out of sample and spans several market regimes.

Selection bias: every design we try is another lottery ticket. The deflated Sharpe ratio
(Bailey & Lopez de Prado, 2014) asks how likely the stitched Sharpe beats the best Sharpe
we would expect from that many tries of a strategy with no edge. The number of tries is
PRIOR_TRIALS (designs tested before gate v2 existed) plus every entry in the ledger
gate2_ledger.jsonl (kept in git), which grows each time this script runs.

A result counts only if it passes all four checks in GATE2.

    python gate2.py --engine velez --bar 1h --lev 1 --features base
    python gate2.py --engine trend
    python gate2.py --engine velez --bar 1h --features rich --start 2023-01-08 --train-days 365 --val-days 120 --test-days 120
"""
import argparse, json, math, os, sys, time
from statistics import NormalDist
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

GATE2 = dict(min_oos_trades=50, min_deflated_sharpe=0.95, must_beat_buy_and_hold_sharpe=True,
             min_profitable_fold_share=0.5)
# Designs tested before gate v2 (6 input sets, 9 bar x leverage runs, the trend design, 8 NEAT runs).
PRIOR_TRIALS = 24
DAY_MS = 86_400_000

# ----------------------------------------------------------------------------- statistics

def daily_sharpe(r):
    sd = r.std()
    return 0.0 if sd == 0 else float(r.mean() / sd)

def expected_max_sharpe(n_trials, var):
    """Expected best Sharpe among n_trials strategies with no edge (Bailey & Lopez de Prado)."""
    if n_trials < 2:
        return 0.0
    Z = NormalDist().inv_cdf; g = 0.5772156649
    return math.sqrt(var) * ((1 - g) * Z(1 - 1 / n_trials) + g * Z(1 - 1 / (n_trials * math.e)))

def deflated_sharpe(r, n_trials, var):
    """Probability the true daily Sharpe exceeds what n_trials no-edge tries would produce."""
    T = len(r); sr = daily_sharpe(r)
    if T < 3 or r.std() == 0:
        return 0.0, sr, 0.0
    z = (r - r.mean()) / r.std()
    skew = float((z ** 3).mean()); kurt = float((z ** 4).mean())
    sr0 = expected_max_sharpe(n_trials, var)
    den = math.sqrt(max(1 - skew * sr + (kurt - 1) / 4 * sr * sr, 1e-9))
    return NormalDist().cdf((sr - sr0) * math.sqrt(T - 1) / den), sr, sr0

def ledger_path(out):
    # tracked in git on purpose: the count of designs tried must survive clones and machines
    return os.environ.get('VELEZ_LEDGER', os.path.join(HERE, 'gate2_ledger.jsonl'))

def read_ledger(out):
    p = ledger_path(out)
    return [json.loads(l) for l in open(p)] if os.path.exists(p) else []

# ----------------------------------------------------------------------------- engines

def evolve(fitness, init, rng, pop_size, gens, elite_share=0.1, mut_rate=0.15, mut_sd=0.3):
    """The same tournament GA the v1 gates use. Returns every generation's top five."""
    pop = init; GL = pop.shape[1]; elites = []
    for _ in range(gens):
        fit = fitness(pop); order = np.argsort(-fit)
        elites.append(pop[order[:5]].copy())
        kids = [pop[i].copy() for i in order[:max(2, int(pop_size * elite_share))]]
        while len(kids) < pop_size:
            i, j = rng.integers(0, pop_size, 2); p1 = pop[i] if fit[i] > fit[j] else pop[j]
            i, j = rng.integers(0, pop_size, 2); p2 = pop[i] if fit[i] > fit[j] else pop[j]
            k = np.where(rng.random(GL) < 0.5, p1, p2)
            kids.append(k + (rng.random(GL) < mut_rate) * rng.normal(0, mut_sd, GL))
        pop = np.array(kids)
    return np.concatenate(elites)

class VelezEngine:
    """The live agent's rules (velez_gate.py): 10 inputs + optional extras, long/short."""
    def __init__(self, a):
        import velez_gate as v
        self.v = v; self.a = a; self.DAY = v.DAY
        self.T, self.C, self.REG, self.X, self.labels, self.start = v.prepare(a.features)
        self.name = f"velez {a.features} {v.BAR} x{a.lev:g}"

    def fit(self, tr, va, seed):
        v, a = self.v, self.a
        fitness = lambda p, r: v.fitness_pop(p, self.C, self.REG, self.X, *r, a.fee, a.slip, a.lev)
        cands = []
        for s in range(a.seeds):
            rng = np.random.default_rng(seed * 100 + s)
            base = rng.normal(0, 1, (a.pop, v.genome_len(0)))
            init = np.insert(base, [v.NB * v.NH] * (self.X.shape[1] * v.NH), 0.0, axis=1)
            cands.append(evolve(lambda p: fitness(p, tr), init, rng, a.pop, a.gens))
        cands = np.concatenate(cands)
        return cands[int(np.argmax(fitness(cands, va)))], len(cands)

    def test(self, g, te):
        """Daily equity (first point = start), benchmark, closing dates, trade count."""
        v, a = self.v, self.a; x, y = te
        eq, n, _, _ = v.run(g, self.C, self.REG, self.X, x, y, a.fee, a.slip, a.lev)
        idx = [min(x + (i + 1) * self.DAY - 1, y - 1) for i in range(len(eq) - 1)] + [y - 1]
        eq = np.r_[10000.0, eq]; bh = 10000.0 * self.C[[x] + idx] / self.C[x]
        dates = [v.iso_day(self.T[x] - 1)] + [v.iso_day(self.T[i]) for i in idx]
        return eq, bh, dates, int(n)

class TrendEngine:
    """Daily BTC-or-cash trend design (trend_gate.py), no leverage."""
    def __init__(self, a):
        import trend_gate as tg, velez_gate as v
        self.tg = tg; self.v = v; self.a = a; self.DAY = 1
        self.T, self.C = tg.daily(); self.start = tg.WARMUP
        self.name = 'trend 1d (BTC or cash)'

    def fit(self, tr, va, seed):
        tg, a = self.tg, self.a; fee = a.fee + a.slip
        cands = []
        for s in range(a.seeds):
            rng = np.random.default_rng(seed * 100 + s)
            cands.append(evolve(lambda p: tg.fit_pop(p, self.C, *tr, fee), rng.normal(0, 1, (a.pop, tg.GL)),
                                rng, a.pop, a.gens, elite_share=0.1, mut_rate=0.2))
        cands = np.concatenate(cands)
        return cands[int(np.argmax(tg.fit_pop(cands, self.C, *va, self.a.fee + self.a.slip)))], len(cands)

    def test(self, g, te):
        x, y = te
        eq, n, _, _ = self.tg._sim(g, self.C, x, y, self.a.fee + self.a.slip, False)
        eq = 10000.0 * eq; bh = 10000.0 * self.C[x:y + 1] / self.C[x]
        dates = [self.v.iso_day(self.T[i]) for i in range(x, y + 1)]
        return eq, bh, dates, int(n)

# ----------------------------------------------------------------------------- walk-forward

def folds(eng, a):
    T, D = eng.T, eng.DAY
    s = eng.start
    if a.start:
        s = max(s, int(np.searchsorted(T, np.datetime64(a.start, 'ms').astype(np.int64))))
    while D > 1 and s < len(T) and T[s] % DAY_MS != 0:   # begin on a UTC day boundary
        s += 1
    last = len(T) - 1 if D == 1 else len(T)
    out = []; x = s
    while True:
        tr = (x, x + a.train_days * D); va = (tr[1], tr[1] + a.val_days * D); te = (va[1], va[1] + a.test_days * D)
        if te[1] > last:
            break
        out.append((tr, va, te)); x += a.test_days * D
    if out and last - out[-1][2][1] >= 30 * D:   # a final, shorter test window up to the data's end
        tr, va, te = out[-1]; k = a.test_days * D
        out.append(((tr[0] + k, tr[1] + k), (va[0] + k, va[1] + k), (te[1], last)))
    return out

def stitch(parts):
    dates, eq, bh = [], [], []
    for d, e, b in parts:
        k0 = 0 if not dates else 1
        le = eq[-1] / e[0] if eq else 1.0; lb = bh[-1] / b[0] if bh else 1.0
        dates += d[k0:]; eq += list(e[k0:] * le); bh += list(b[k0:] * lb)
    return dates, np.array(eq), np.array(bh)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--engine', choices=['velez', 'trend'], default='velez')
    ap.add_argument('--features', default='base')
    ap.add_argument('--bar', default='1h')
    ap.add_argument('--lev', type=float, default=1.0)
    ap.add_argument('--fee', type=float, default=0.001)
    ap.add_argument('--slip', type=float, default=0.0002)
    ap.add_argument('--pop', type=int, default=150)
    ap.add_argument('--gens', type=int, default=40)
    ap.add_argument('--seeds', type=int, default=2)
    ap.add_argument('--train-days', type=int, default=365)
    ap.add_argument('--val-days', type=int, default=120)
    ap.add_argument('--test-days', type=int, default=120)
    ap.add_argument('--start', default=None, help='first train day, YYYY-MM-DD (to line up runs on the same folds)')
    ap.add_argument('--seed-offset', type=int, default=0, help='re-run the same design with different random seeds')
    ap.add_argument('--tag', default='', help='suffix for output file names')
    ap.add_argument('--no-ledger', action='store_true', help='do not record this run as a trial (smoke tests)')
    a = ap.parse_args()
    os.environ['VELEZ_BAR'] = a.bar if a.engine == 'velez' else '5m'
    from velez_gate import OUT, iso_day
    eng = VelezEngine(a) if a.engine == 'velez' else TrendEngine(a)
    F = folds(eng, a)
    if not F:
        sys.exit('not enough data for one fold')
    t0 = time.time(); parts = []; rows = []; trades = 0; tried = 0
    for k, (tr, va, te) in enumerate(F):
        g, n_c = eng.fit(tr, va, seed=k + 1000 * a.seed_offset); tried += n_c
        eq, bh, dates, n = eng.test(g, te); trades += n
        parts.append((dates, eq, bh))
        r = np.diff(np.log(np.maximum(eq, 1e-9))); rb = np.diff(np.log(bh))
        rows.append(dict(fold=k + 1, train=(iso_day(eng.T[tr[0]]), iso_day(eng.T[tr[1] - 1])),
                         test=(dates[0], dates[-1]), test_return=round(float(eq[-1] / eq[0] - 1), 3),
                         buy_and_hold=round(float(bh[-1] / bh[0] - 1), 3), trades=n,
                         sharpe=round(daily_sharpe(r) * math.sqrt(365), 2),
                         bh_sharpe=round(daily_sharpe(rb) * math.sqrt(365), 2)))
        print(f"fold {k + 1}/{len(F)} test {dates[0]}..{dates[-1]}: {rows[-1]['test_return']:+.1%} "
              f"(BTC {rows[-1]['buy_and_hold']:+.1%}), {n} trades, {time.time() - t0:.0f}s", flush=True)
    dates, eq, bh = stitch(parts)
    r = np.diff(np.log(np.maximum(eq, 1e-9))); rb = np.diff(np.log(bh))
    tag = f"{a.engine}_{a.features.replace(',', '+')}_{a.bar}_x{a.lev:g}{a.tag}" if a.engine == 'velez' else f"trend_1d{a.tag}"
    ledger = [e for e in read_ledger(OUT) if e['name'] != tag]
    n_trials = PRIOR_TRIALS + len(ledger) + 1
    srs = [e['daily_sharpe'] for e in ledger] + [daily_sharpe(r)]
    var = max(float(np.var(srs)) if len(srs) >= 3 else 0.0, 1.0 / len(r))   # floor: sampling variance with no edge
    dsr, sr, sr0 = deflated_sharpe(r, n_trials, var)
    yrs = len(r) / 365
    oos = dict(start=dates[0], end=dates[-1], days=len(r), total_return=round(float(eq[-1] / eq[0] - 1), 3),
               cagr=round(float((eq[-1] / eq[0]) ** (1 / yrs) - 1), 3) if eq[-1] > 0 else -1.0,
               sharpe=round(sr * math.sqrt(365), 2), max_dd=round(float(1 - (eq / np.maximum.accumulate(eq)).min()), 3),
               trades=trades, buy_and_hold=dict(total_return=round(float(bh[-1] / bh[0] - 1), 3),
                                                 sharpe=round(daily_sharpe(rb) * math.sqrt(365), 2),
                                                 max_dd=round(float(1 - (bh / np.maximum.accumulate(bh)).min()), 3)))
    profitable = sum(1 for x in rows if x['test_return'] > 0) / len(rows)
    checks = dict(trades=trades >= GATE2['min_oos_trades'], deflated_sharpe=dsr >= GATE2['min_deflated_sharpe'],
                  beats_buy_and_hold_sharpe=oos['sharpe'] > oos['buy_and_hold']['sharpe'],
                  consistent=profitable >= GATE2['min_profitable_fold_share'])
    res = dict(name=tag, engine=a.engine, strategy=eng.name, config=vars(a), folds=rows, out_of_sample=oos,
               selection=dict(trials=n_trials, sharpe_variance=var, expected_max_sharpe_annual=round(sr0 * math.sqrt(365), 2),
                              deflated_sharpe=round(dsr, 3), candidates_scored_on_validation=tried),
               profitable_fold_share=round(profitable, 2), gate=dict(criteria=GATE2, checks=checks, passed=all(checks.values())),
               minutes=round((time.time() - t0) / 60, 1))
    os.makedirs(OUT, exist_ok=True)
    json.dump(res, open(os.path.join(OUT, f'gate2_{tag}.json'), 'w'), indent=1)
    run = {'schema': 'velez-run/v1', 'strategy': f"{eng.name} (walk-forward)",
           'description': f"{len(F)} folds; each refitted on earlier data only, picked on validation, scored once on "
                          f"its test window. The test windows are stitched together.",
           'config': dict(engine=a.engine, bar=a.bar, lev=a.lev, fee=a.fee, slip=a.slip, features=a.features,
                          train_days=a.train_days, val_days=a.val_days, test_days=a.test_days),
           'window': {'kind': 'test', 'start': dates[0], 'end': dates[-1]}, 'start_capital': 10000.0,
           'equity': [[d, round(float(v), 2)] for d, v in zip(dates, eq)],
           'benchmark': {'name': 'BTC buy-and-hold', 'equity': [[d, round(float(v), 2)] for d, v in zip(dates, bh)]},
           'trades': [], 'trade_count': trades, 'trials': n_trials,
           'selection': dict(trials=n_trials, sharpe_variance=var, deflated_sharpe=round(dsr, 3))}
    run_file = os.path.join(OUT, f'run_gate2_{tag}.json')
    json.dump(run, open(run_file, 'w'))
    if not a.no_ledger:
        ledger.append(dict(name=tag, daily_sharpe=sr, days=len(r), passed=res['gate']['passed'], when=time.strftime('%Y-%m-%d')))
        with open(ledger_path(OUT), 'w') as f:
            f.write(''.join(json.dumps(e) + '\n' for e in ledger))
    print(json.dumps({k: res[k] for k in ('out_of_sample', 'selection', 'profitable_fold_share', 'gate')}, indent=1))
    print(('PASS' if res['gate']['passed'] else 'FAIL') + f' — {tag} — run file: {run_file}')

if __name__ == '__main__':
    main()
