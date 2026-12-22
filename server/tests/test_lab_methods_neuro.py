"""Mechanics of the neuro family: a NEAT-style network whose topology evolves with its weights.

Synthetic prices only. These tests check the genome's structure rules, the topology mutations,
the forward pass, causality and determinism; they say nothing about returns (AGENTS.md).
"""
import datetime as dt
import json
import unittest

import numpy as np

from tests import lab_fixtures as F
from trading_agents.lab import methods
from trading_agents.lab.agents import tidy
from trading_agents.lab.methods import neuro as N
from trading_agents.lab.methods import simulator as S
from trading_agents.lab.methods.base import MarketData
from trading_agents.lab.types import Bars, Costs, Funding, Window

H = F.HOUR_MS
T0 = F._day_ms('2024-01-01')
COSTS = Costs(fee=0.001, slippage=0.0002)
K = len(N.FEATURES)
OUT = K


def market(c, symbol='BTCUSDT', rate=0.0001):
    n = len(c)
    t = T0 + np.arange(n) * H
    o = np.r_[c[0], c[:-1]]
    bars = Bars(symbol, '1h', 'perp', np.column_stack([t, o, np.maximum(o, c) * 1.001, np.minimum(o, c) * 0.999, c,
                                                      np.ones(n), np.ones(n) / 2]))
    prints = Funding(symbol, np.array([[T0 + k * 8 * H, rate] for k in range(1, n // 8)]))
    return MarketData([bars], [prints])


def noise(n, seed=0, vol=0.004):
    return 100 * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, vol, n)))


def base(**net):
    p = dict(symbol='BTCUSDT', interval='1h', entry=0.3, exit=0.0, vol_lookback=48, vol_target=0.5, max_lev=2.0,
             direction='both', net=dict(nodes=[[OUT, 1.0, 0.0]], conns=[]))
    p['net'].update(net)
    return p


W = Window('train', dt.date(2024, 1, 10), dt.date(2024, 1, 30))


class Genome(unittest.TestCase):
    m = methods.get('neuro')

    def test_registered_with_a_code_hash(self):
        self.assertIn('neuro', methods.REGISTRY)
        self.assertEqual(len(self.m.code_hash()), 64)

    def test_samples_start_minimal_and_pass_check(self):
        rng = np.random.default_rng(1)
        for _ in range(50):
            p = tidy(self.m.sample(rng))
            self.m.check(p)
            hidden, links = N.complexity(p)
            self.assertEqual(hidden, 0)                   # NEAT starts from the smallest network
            self.assertTrue(1 <= links <= 3)

    def test_params_survive_json_and_tidy(self):
        p = tidy(self.m.mutate(tidy(self.m.sample(np.random.default_rng(2))), np.random.default_rng(3)))
        self.assertEqual(json.loads(json.dumps(p)), p)
        self.m.check(p)

    def test_check_rejects_a_backward_link(self):
        p = base(nodes=[[OUT, 1.0, 0.0], [K + 1, 0.5, 0.0]], conns=[[OUT, K + 1, 1.0, True]])
        with self.assertRaises(ValueError):
            self.m.check(p)

    def test_check_rejects_a_link_to_a_missing_node(self):
        with self.assertRaises(ValueError):
            self.m.check(base(conns=[[0, K + 7, 1.0, True]]))

    def test_check_rejects_duplicate_links_and_out_of_bounds_weights(self):
        with self.assertRaises(ValueError):
            self.m.check(base(conns=[[0, OUT, 1.0, True], [0, OUT, 0.5, True]]))
        with self.assertRaises(ValueError):
            self.m.check(base(conns=[[0, OUT, N.MAX_WEIGHT + 1, True]]))

    def test_check_rejects_exit_above_entry(self):
        with self.assertRaises(ValueError):
            self.m.check(dict(base(), exit=0.5, entry=0.3))

    def test_mutation_grows_topology_and_stays_valid(self):
        rng = np.random.default_rng(4)
        p = tidy(self.m.sample(rng))
        grew_node = grew_link = False
        for _ in range(300):
            q = tidy(self.m.mutate(p, rng, strength=2.0))
            self.m.check(q)
            h0, l0 = N.complexity(p)
            h1, l1 = N.complexity(q)
            grew_node |= h1 > h0
            grew_link |= l1 > l0
            p = q
        self.assertTrue(grew_node and grew_link)
        hidden, _ = N.complexity(p)
        self.assertLessEqual(hidden, N.MAX_HIDDEN)
        self.assertLessEqual(len(p['net']['conns']), N.MAX_CONNS)

    def test_add_node_splits_a_link_and_keeps_its_function_at_first(self):
        p = base(conns=[[0, OUT, 0.7, True]])
        q = N.add_node(p['net'], 0)
        disabled = [c for c in q['conns'] if not c[3]]
        self.assertEqual(disabled, [[0, OUT, 0.7, False]])
        new = [n for n in q['nodes'] if n[0] != OUT]
        self.assertEqual(len(new), 1)
        nid, depth, bias = new[0]
        self.assertTrue(0 < depth < 1)
        self.assertIn([0, nid, 1.0, True], q['conns'])
        self.assertIn([nid, OUT, 0.7, True], q['conns'])


class Forward(unittest.TestCase):
    m = methods.get('neuro')

    def test_features_are_causal_and_bounded(self):
        c = noise(30 * 24, seed=5)
        bars = market(c).bars('BTCUSDT', '1h', 'perp').data
        f = N.features(bars)
        self.assertEqual(f.shape, (len(c), K))
        ok = np.isfinite(f)
        self.assertTrue(np.all(np.abs(f[ok]) <= 1.0))
        self.assertTrue(np.all(ok[N.WARMUP:]))
        cut = 400
        bars2 = bars.copy()
        bars2[cut:, 1:5] *= 1.3
        f2 = N.features(bars2)
        self.assertTrue(np.array_equal(f[:cut], f2[:cut], equal_nan=True))

    def test_output_is_tanh_of_the_weighted_sum(self):
        x = np.array([[0.5] + [0.0] * (K - 1), [-0.25] + [0.0] * (K - 1)])
        net = dict(nodes=[[OUT, 1.0, 0.1]], conns=[[0, OUT, 2.0, True], [1, OUT, 9.0, False]])
        np.testing.assert_allclose(N.forward(net, x), np.tanh(0.1 + 2.0 * x[:, 0]))

    def test_hidden_node_feeds_forward(self):
        x = np.array([[0.5, -0.2] + [0.0] * (K - 2)])
        h = K + 1
        net = dict(nodes=[[OUT, 1.0, 0.0], [h, 0.5, 0.2]],
                   conns=[[0, h, 1.5, True], [1, h, -1.0, True], [h, OUT, 2.0, True], [1, OUT, 0.5, True]])
        hv = np.tanh(0.2 + 1.5 * 0.5 + -1.0 * -0.2)
        np.testing.assert_allclose(N.forward(net, x), np.tanh(2.0 * hv + 0.5 * -0.2))

    def test_an_empty_network_never_trades(self):
        ev = self.m.evaluate(base(), market(noise(30 * 24, seed=6)), W, COSTS)
        self.assertEqual(ev.trades, [])

    def test_a_trend_follower_goes_long_in_a_rise_and_short_in_a_fall(self):
        # ret_24 -> output with a large weight: long when the last day rose, short when it fell.
        i = N.FEATURES.index('ret_24')
        p = base(conns=[[i, OUT, 4.0, True]])
        up = 100 * np.exp(np.linspace(0, 0.6, 30 * 24)) * (1 + np.random.default_rng(7).normal(0, 0.0005, 30 * 24))
        self.assertEqual(self.m.evaluate(p, market(up), W, COSTS).trades[0]['side'], 'long')
        down = up[::-1].copy()
        self.assertEqual(self.m.evaluate(p, market(down), W, COSTS).trades[0]['side'], 'short')
        longs = self.m.evaluate(dict(p, direction='long'), market(down), W, COSTS).trades
        self.assertTrue(all(t['side'] == 'long' for t in longs))

    def test_costs_and_funding_are_charged(self):
        i = N.FEATURES.index('ret_1')
        p = base(conns=[[i, OUT, 3.0, True]], )
        ev = self.m.evaluate(dict(p, entry=0.2), market(noise(30 * 24, seed=8), rate=0.0005), W, COSTS)
        self.assertGreater(len(ev.trades), 3)
        self.assertGreater(ev.metrics['fees'], 0.0)
        self.assertNotEqual(sum(t['funding'] for t in ev.trades), 0.0)

    def test_future_bars_never_change_past_decisions(self):
        rng = np.random.default_rng(9)
        p = tidy(self.m.sample(rng))
        for _ in range(40):
            p = tidy(self.m.mutate(p, rng, strength=2.0))
        p = dict(p, interval='1h', entry=0.05, exit=0.0)
        c = noise(30 * 24, seed=10, vol=0.006)
        k = 18 * 24 + 7
        c2 = c.copy()
        c2[k:] = c[k - 1] * np.exp(np.cumsum(np.random.default_rng(11).normal(0, 0.02, len(c) - k)))
        a, b = self.m.evaluate(p, market(c), W, COSTS), self.m.evaluate(p, market(c2), W, COSTS)
        cut = T0 + k * H
        before = lambda ev: [(t['entry_time'], t['side'], t['notional']) for t in ev.trades  # noqa: E731
                             if S.parse_time(t['entry_time']) < cut]
        self.assertGreater(len(before(a)), 0)
        self.assertEqual(before(a), before(b))

    def test_same_seed_same_genome_and_run(self):
        data = F.synthetic_market(('BTCUSDT',), days=330)
        w = Window('train', dt.date(2024, 10, 27), dt.date(2024, 11, 25))
        runs = []
        for _ in range(2):
            rng = np.random.default_rng(42)
            p = tidy(self.m.sample(rng))
            for _ in range(10):
                p = tidy(self.m.mutate(p, rng))
            runs.append((p, self.m.evaluate(p, data, w, COSTS)))
        self.assertEqual(runs[0][0], runs[1][0])
        self.assertEqual(runs[0][1].equity, runs[1][1].equity)
        self.assertEqual(runs[0][1].trades, runs[1][1].trades)


if __name__ == '__main__':
    unittest.main()
