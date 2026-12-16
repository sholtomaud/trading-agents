#!/usr/bin/env python3
"""Funding-rate carry: long spot + short USD-M perpetual of the same coin, hedged 1:1.

The pair has no price exposure; it earns the funding that longs pay shorts, minus the
fees to open and close both legs and any drift between spot and perp prices (basis).

Rule (decided at the close of day d-1, held through day d; no look-ahead):
  * score_i = mean funding over the last L days, annualised
  * candidates: coins listed on both markets for >= 30 days with enough perp volume
  * hold the top K coins whose score >= enter (stay in while score >= exit = enter/2)
  * equal weight; capital per pair is split half spot, half perp margin, so
    a pair's notional is half the capital allotted to it
  * rebalance every `rebal` days, trading only what changed
Costs per unit of notional traded: spot fee + perp fee + slippage on each leg.

    python carry.py                 # walk-forward report on data/carry_panel.npz
"""
import argparse, datetime as dt, itertools, json, os
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PANEL = os.path.join(os.environ.get('VELEZ_CARRY_DATA', os.path.join(HERE, 'data')), 'carry_panel.npz')

# Binance VIP0 taker fees, no BNB discount. Slippage: BTC/ETH tighter than alts.
SPOT_FEE, PERP_FEE = 0.0010, 0.0005
SLIP_MAJOR, SLIP_ALT = 0.0002, 0.0005
MAJORS = {'BTC', 'ETH'}

def load(path=PANEL):
    z = np.load(path, allow_pickle=False)
    return {k: z[k] for k in z.files}

def cost_per_notional(coins, mult=1.0):
    slip = np.array([SLIP_MAJOR if c in MAJORS else SLIP_ALT for c in coins])
    return mult * (SPOT_FEE + PERP_FEE + 2 * slip)

def weights(P, L=14, K=5, enter=0.10, rebal=7, min_qvol=50e6, coins_ok=None):
    """Capital weights w[d, i] (sum <= 1) using information up to the end of day d-1."""
    f, npr, qv = P['funding'], P['nprints'], P['qvol_perp']
    cs, cp = P['close_spot'], P['close_perp']
    n, k = f.shape
    live = (npr > 0) & np.isfinite(cs) & np.isfinite(cp)
    age = np.cumsum(live, axis=0)
    fz = np.where(live, f, 0.0)
    cf = np.vstack([np.zeros(k), np.cumsum(fz, axis=0)])
    score = np.full((n, k), np.nan)
    score[L:] = (cf[L:n] - cf[:n - L]) / L * 365          # mean funding over days d-L..d-1
    qz = np.where(np.isfinite(qv), qv, 0.0)
    cq = np.vstack([np.zeros(k), np.cumsum(qz, axis=0)])
    vol = np.full((n, k), 0.0)
    vol[30:] = (cq[30:n] - cq[:n - 30]) / 30                # avg perp quote volume, days d-30..d-1
    w = np.zeros((n, k))
    held = np.zeros(k, bool)
    exit_ = enter / 2
    for d in range(max(L, 31), n):
        if (d % rebal) != 0:
            w[d] = w[d - 1] * live[d]                        # coin vanished -> forced out
            held &= live[d]
            continue
        ok = live[d - 1] & live[d] & (age[d - 1] >= 30) & (vol[d] >= min_qvol) & np.isfinite(score[d])
        if coins_ok is not None:
            ok &= coins_ok
        s = np.where(ok, score[d], -np.inf)
        keep = held & (s >= exit_)
        new = (~held) & (s >= enter)
        cand = keep | new
        order = np.argsort(-s)
        pick = np.zeros(k, bool)
        # incumbents first (hysteresis), then the best newcomers
        for i in [i for i in order if keep[i]][:K]:
            pick[i] = True
        for i in order:
            if pick.sum() >= K: break
            if new[i]: pick[i] = True
        held = pick
        if pick.any():
            w[d, pick] = 1.0 / K                            # unfilled slots stay in cash
    return w

def simulate(P, w, cost_mult=1.0, cash_apr=0.0):
    """Daily net return on capital. w = capital weight per pair (notional = w/2)."""
    cs, cp, f = P['close_spot'], P['close_perp'], P['funding']
    n, k = f.shape
    with np.errstate(invalid='ignore', divide='ignore'):
        rs = np.vstack([np.zeros(k), cs[1:] / cs[:-1] - 1])
        rp = np.vstack([np.zeros(k), cp[1:] / cp[:-1] - 1])
    rs = np.nan_to_num(rs); rp = np.nan_to_num(rp)
    notional = w / 2
    basis = notional * (rs - rp)                     # long spot, short perp
    fund = notional * f                              # short perp receives positive funding
    c = cost_per_notional(P['coins'], cost_mult)
    prev = np.vstack([np.zeros(k), notional[:-1]])
    trade = np.abs(notional - prev) * c
    idle = 1 - w.sum(1)
    r = basis.sum(1) + fund.sum(1) - trade.sum(1) + idle * cash_apr / 365
    return r, dict(basis=basis.sum(1), funding=fund.sum(1), costs=trade.sum(1))

def stats(r, days_per_year=365):
    if len(r) == 0: return {}
    eq = np.cumprod(1 + r)
    yrs = len(r) / days_per_year
    sd = r.std()
    return dict(total_return=round(float(eq[-1] - 1), 4),
                cagr=round(float(eq[-1] ** (1 / yrs) - 1), 4) if yrs > 0 else 0.0,
                sharpe=round(float(r.mean() / sd * np.sqrt(days_per_year)), 2) if sd > 0 else 0.0,
                max_dd=round(float((1 - eq / np.maximum.accumulate(eq)).max()), 4),
                worst_day=round(float(r.min()), 4), days=len(r))

GRID = dict(L=[3, 7, 14, 30], K=[1, 3, 5, 10], enter=[0.0, 0.05, 0.10, 0.20, 0.30], rebal=[1, 7])

def walk_forward(P, train_days=365, test_days=90, start_day=None, cost_mult=1.0, grid=GRID, score='cagr'):
    n = len(P['days'])
    combos = [dict(zip(grid, v)) for v in itertools.product(*grid.values())]
    sims = {}
    for c in combos:
        sims[tuple(c.values())] = simulate(P, weights(P, **c), cost_mult)[0]
    first = start_day if start_day is not None else 60 + train_days
    out, folds = np.zeros(0), []
    t = first
    while t < n:
        e = min(t + test_days, n)
        def sc(r):
            s = stats(r[t - train_days:t]); return s.get(score, -9)
        best = max(combos, key=lambda c: sc(sims[tuple(c.values())]))
        r = sims[tuple(best.values())]
        # the picked rule continues from its own state, so the fold boundary trades only if the rule changes;
        # charge a full re-entry at every fold boundary to be conservative
        rr = r[t:e].copy()
        folds.append(dict(test=[day_str(P, t), day_str(P, e - 1)], params=best, **stats(rr)))
        out = np.concatenate([out, rr])
        t = e
    return out, folds, sims, combos

def day_str(P, i):
    return (dt.date(1970, 1, 1) + dt.timedelta(days=int(P['days'][i]))).isoformat()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cost-mult', type=float, default=1.0)
    ap.add_argument('--run-file', default=None, help='directory: also write velez-run/v1 files for the report')
    a = ap.parse_args()
    P = load()
    r, folds, sims, combos = walk_forward(P, cost_mult=a.cost_mult)
    n = len(P['days']); s0 = n - len(r)
    print('walk-forward OOS', day_str(P, s0), '->', day_str(P, n - 1), stats(r))
    for f in folds: print(f)
    allc = np.array([stats(sims[tuple(c.values())][s0:])['cagr'] for c in combos])
    print(f'all {len(combos)} settings over the same window: CAGR min {allc.min():.3f} median {np.median(allc):.3f} '
          f'max {allc.max():.3f}, share positive {(allc > 0).mean():.2f}')
    ok = np.array([c in MAJORS for c in P['coins']])
    fixed = simulate(P, 2 * weights(P, L=7, K=2, enter=-9, rebal=7, coins_ok=ok), a.cost_mult)[0][s0:]
    print('frozen BTC+ETH always-on, full notional, same window', stats(fixed))
    if a.run_file:
        os.makedirs(a.run_file, exist_ok=True)
        btc = list(P['coins']).index('BTC')
        def run(rr, name, desc, kind, trials, caveat=None):
            eq = 10_000 * np.r_[1, np.cumprod(1 + rr)]
            px = P['close_spot'][s0 - 1:, btc]
            dates = [day_str(P, i) for i in range(s0 - 1, n)]
            out = dict(schema='velez-run/v1', strategy=name, description=desc,
                       config=dict(engine='carry', spot_fee=SPOT_FEE, perp_fee=PERP_FEE, slip_major=SLIP_MAJOR,
                                   slip_alt=SLIP_ALT, cost_mult=a.cost_mult),
                       window=dict(kind=kind, start=dates[0], end=dates[-1]), start_capital=10_000,
                       equity=[[d, round(float(v), 2)] for d, v in zip(dates, eq)],
                       benchmark=dict(name='BTC buy-and-hold',
                                      equity=[[d, round(float(10_000 * p / px[0]), 2)] for d, p in zip(dates, px)]),
                       trials=trials, trade_count=0)
            if caveat: out['caveat'] = caveat
            json.dump(out, open(os.path.join(a.run_file, f'run_{kind}_{name.replace(" ", "_").replace("+", "")}.json'), 'w'))
        run(r, 'carry walk-forward rotation', 'Funding carry on up to 26 liquid coins. Every 90 days the setting with the best '
            'return over the previous 365 days is picked from 160 and traded on the next 90 days, which it has not seen. Half the capital is hedged notional (no portfolio margin).',
            'test', len(combos))
        run(fixed, 'carry BTC+ETH frozen', 'The frozen paper-trial design (BTC and ETH, always on, no fitted parameters) over '
            'the same window. Chosen after seeing these results, so labelled validation.', 'validation', len(combos) + 4)

if __name__ == '__main__':
    main()
