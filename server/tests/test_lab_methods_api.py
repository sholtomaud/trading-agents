"""The method plug-in API: registry, code hashes, needs, sample/mutate bounds, behaviour descriptors.

Evaluations here run on synthetic data to exercise the API; they are not returns.
"""
import datetime as dt
import math
import unittest

import numpy as np

from tests import lab_fixtures as F
from trading_agents.lab import methods
from trading_agents.lab.methods.base import Evaluation, MarketData, Method, Needs
from trading_agents.lab.types import Costs, Trial, Window

FAMILIES = ('velez_gate', 'trend', 'carry', 'mean_reversion', 'breakout')
UNIVERSE = ('BTCUSDT', 'ETHUSDT')
# 330 days of synthetic bars; the window leaves 300 days for the longest warm-up (trend, 1d breakouts)
WINDOW = Window('train', dt.date(2024, 10, 27), dt.date(2024, 11, 25))


class Registry(unittest.TestCase):
    def test_families_are_registered(self):
        for fam in FAMILIES:
            m = methods.get(fam, universe=UNIVERSE)
            self.assertIsInstance(m, Method)
            self.assertEqual(m.family, fam)
            self.assertIn(fam, methods.REGISTRY)

    def test_unknown_family(self):
        with self.assertRaises(KeyError):
            methods.get('astrology')

    def test_code_hash_is_stable_and_covers_vendored_files(self):
        for fam in FAMILIES:
            m = methods.get(fam, universe=UNIVERSE)
            h = m.code_hash()
            self.assertRegex(h, r'^[0-9a-f]{64}$')
            self.assertEqual(h, methods.get(fam, universe=UNIVERSE).code_hash())
        self.assertEqual(len({methods.get(f, universe=UNIVERSE).code_hash() for f in FAMILIES}), len(FAMILIES))
        for fam, vendored in (('velez_gate', 'velez_gate.py'), ('trend', 'trend_gate.py'), ('carry', 'paper_carry.py')):
            self.assertTrue(any(p.endswith(vendored) for p in methods.get(fam).sources()), fam)


class SampleMutate(unittest.TestCase):
    def test_sample_and_mutate_stay_in_bounds(self):
        for fam in FAMILIES:
            m = methods.get(fam, universe=UNIVERSE)
            rng = np.random.default_rng(0)
            with self.subTest(fam):
                for _ in range(40):
                    p = m.sample(rng)
                    m.check(p)
                    for strength in (0.1, 1.0, 5.0):
                        p = m.mutate(p, rng, strength)
                        m.check(p)
                    self.assertTrue(set(m.needs(p).symbols) <= set(UNIVERSE))

    def test_mutate_changes_something_and_does_not_touch_its_input(self):
        for fam in FAMILIES:
            m = methods.get(fam, universe=UNIVERSE)
            rng = np.random.default_rng(1)
            p = m.sample(rng)
            frozen = repr(p)
            kids = [m.mutate(p, rng, 1.0) for _ in range(10)]
            self.assertEqual(repr(p), frozen, fam)
            self.assertTrue(any(repr(k) != frozen for k in kids), fam)

    def test_sampling_is_deterministic_with_a_seed(self):
        for fam in FAMILIES:
            m = methods.get(fam, universe=UNIVERSE)
            a = [m.sample(np.random.default_rng(7)) for _ in range(2)]
            self.assertEqual(repr(a[0]), repr(a[1]), fam)

    def test_check_rejects_out_of_bounds(self):
        for fam in FAMILIES:
            m = methods.get(fam, universe=UNIVERSE)
            with self.subTest(fam), self.assertRaises(ValueError):
                m.check({})
        mr = methods.get('mean_reversion', universe=UNIVERSE)
        p = mr.sample(np.random.default_rng(0))
        with self.assertRaises(ValueError):
            mr.check(dict(p, entry_z=99.0))
        with self.assertRaises(ValueError):
            mr.check(dict(p, symbol='DOGEUSDT'))


class Behaviour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = F.synthetic_market(UNIVERSE, days=330)

    def test_descriptors_are_finite_and_normalised(self):
        for fam in FAMILIES:
            m = methods.get(fam, universe=UNIVERSE)
            rng = np.random.default_rng(3)
            with self.subTest(fam):
                for _ in range(3):
                    p = m.sample(rng)
                    ev = m.evaluate(p, self.data, WINDOW, Costs())
                    self.assertIsInstance(ev, Evaluation)
                    b = m.behaviour(ev)
                    self.assertEqual(len(b), len(methods.BEHAVIOUR_LABELS))
                    for x in b:
                        self.assertTrue(math.isfinite(x) and 0.0 <= x <= 1.0, (fam, b))
                    if fam != 'velez_gate':      # velez_gate.to_run dates its first mark at the first day's close
                        self.assertEqual(ev.equity[0][1], 10000.0)
                    for k in ('sharpe', 'total_return', 'max_dd', 'trades', 'fees', 'buy_and_hold_return'):
                        self.assertIn(k, ev.metrics)
                    run = ev.to_run()
                    self.assertEqual(run['schema'], 'velez-run/v1')
                    self.assertEqual(run['window']['kind'], 'train')

    def test_trial_carries_everything_the_ledger_needs(self):
        m = methods.get('breakout', universe=UNIVERSE)
        p = m.sample(np.random.default_rng(4))
        ev = m.evaluate(p, self.data, WINDOW, Costs())
        t = m.trial(p, ev, agent_id='a', room_id='r')
        self.assertIsInstance(t, Trial)
        self.assertEqual((t.family, t.code_hash, t.window), ('breakout', m.code_hash(), WINDOW))
        self.assertEqual(t.symbols, m.needs(p).symbols)
        self.assertEqual(t.metrics, ev.metrics)
        self.assertEqual(t.behaviour, m.behaviour(ev))


class Data(unittest.TestCase):
    def test_market_data_lookup_and_missing(self):
        d = F.synthetic_market(('BTCUSDT',), days=5)
        self.assertEqual(d.bars('BTCUSDT', '1h', 'perp').market, 'perp')
        self.assertEqual(d.missing(Needs(bars=(('BTCUSDT', '1h', 'spot'),), funding=('BTCUSDT',))), [])
        self.assertEqual(len(d.missing(Needs(bars=(('ETHUSDT', '1h', 'spot'),), funding=('ETHUSDT',)))), 2)
        with self.assertRaises(KeyError):
            MarketData().bars('BTCUSDT', '1h', 'spot')

    def test_evaluate_refuses_missing_warmup(self):
        m = methods.get('mean_reversion', universe=UNIVERSE)
        d = F.synthetic_market(('BTCUSDT',), days=30)
        p = dict(m.sample(np.random.default_rng(0)), symbol='BTCUSDT')
        with self.assertRaises(ValueError):
            m.evaluate(p, d, Window('train', dt.date(2025, 1, 1), dt.date(2025, 2, 1)), Costs())


if __name__ == '__main__':
    unittest.main()
