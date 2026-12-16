#!/usr/bin/env python3
"""Funding carry: causality, sign and cost checks on synthetic data (no download needed).

    python -m unittest test_carry   (from this folder)

Vendored from velez-agent; converted from bare functions to unittest (the only test runner here).
"""
import datetime as dt, os, sys, unittest
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import carry as C
import paper_carry as PC

def panel(n=400, k=4, seed=0):
    rng = np.random.default_rng(seed)
    cs = 100 * np.exp(np.cumsum(rng.normal(0, 0.03, (n, k)), 0))
    cp = cs * (1 + rng.normal(0, 0.0005, (n, k)))
    return dict(days=np.arange(n), coins=np.array(['BTC', 'ETH', 'SOL', 'XRP'][:k]), close_spot=cs, close_perp=cp,
                qvol_perp=np.full((n, k), 1e9), funding=rng.normal(1e-4, 3e-4, (n, k)), nprints=np.full((n, k), 3.0))

def _test_weights_are_causal():
    P = panel()
    for kw in (dict(L=7, K=1, enter=0.0, rebal=1), dict(L=14, K=3, enter=0.1, rebal=7)):
        w = C.weights(P, **kw)
        for k in (100, 250, 390):
            Q = {a: (b.copy() if isinstance(b, np.ndarray) else b) for a, b in P.items()}
            Q['funding'][k:] = np.random.default_rng(k).normal(0, 1e-3, Q['funding'][k:].shape)
            Q['qvol_perp'][k:] *= 0.001
            assert np.array_equal(w[:k + 1], C.weights(Q, **kw)[:k + 1]), f'weight at day <= {k} uses day >= {k} data'

def _test_flat_prices_earn_funding_minus_costs():
    P = panel(); P['close_perp'] = P['close_spot'].copy()
    P['funding'][:] = 0.0003
    w = np.zeros_like(P['funding']); w[50:, 0] = 1.0
    r, parts = C.simulate(P, w)
    cost = 0.5 * C.cost_per_notional(['BTC'])[0]
    assert abs(r[50] - (0.5 * 0.0003 - cost)) < 1e-12
    assert abs(r[51] - 0.5 * 0.0003) < 1e-12           # no trading after entry
    assert abs(parts['basis'][50:]).max() < 1e-12      # perfect hedge: price moves cancel

def _test_negative_funding_costs_the_short():
    P = panel(); P['close_perp'] = P['close_spot'].copy(); P['funding'][:] = -0.0002
    w = np.zeros_like(P['funding']); w[10:, 1] = 1.0
    assert C.simulate(P, w)[0][11] < 0

def _test_estimate_funding_formula():
    rows = np.array([[h * 3_600_000, 0.0002, 0.0002] for h in range(8)], float)
    # premium 2bp: interest - premium = -1bp, inside the clamp, so F = 1bp
    assert abs(PC.estimate_funding(rows, 8 * 3_600_000) - 0.0001) < 1e-12
    rows[:, 1:] = 0.01                                  # huge premium: clamp binds, F = P - 5bp
    assert abs(PC.estimate_funding(rows, 8 * 3_600_000) - (0.01 - 0.0005)) < 1e-12
    assert PC.estimate_funding(rows, 100 * 3_600_000) is None

def _test_replay_is_market_neutral():
    start = dt.date(2026, 1, 10); today = dt.date(2026, 1, 20)
    def fake(coin, days):
        px = {d: 100.0 * (1.1 ** i) for i, d in enumerate(days)}         # rallies 10% a day
        return dict(spot=px, perp=dict(px), fund={d: (0.0003, False) for d in days})
    run = PC.replay(dict(name='t', coins=['BTC', 'ETH'], notional_per_coin=0.5, trial_start=start.isoformat()),
                    today=today, fetcher=fake)
    eq = [v for _, v in run['equity']]
    assert run['window']['start'] == '2026-01-09' and run['window']['end'] == '2026-01-19' and len(eq) == 11
    fee = 10_000 * sum(0.5 * c for c in C.cost_per_notional(['BTC', 'ETH']))
    assert abs(eq[-1] - (10_000 - fee + 10 * 10_000 * 0.0003)) < 0.05
    assert run['benchmark']['equity'][-1][1] > 25_000                    # BTC ran away, carry did not care

class Carry(unittest.TestCase):
    def test_weights_are_causal(self): _test_weights_are_causal()
    def test_flat_prices_earn_funding_minus_costs(self): _test_flat_prices_earn_funding_minus_costs()
    def test_negative_funding_costs_the_short(self): _test_negative_funding_costs_the_short()
    def test_estimate_funding_formula(self): _test_estimate_funding_formula()
    def test_replay_is_market_neutral(self): _test_replay_is_market_neutral()

if __name__ == '__main__':
    unittest.main(verbosity=2)
