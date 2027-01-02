"""The gate allows for how many candidates have had a final test: with enough tries, one passes by luck."""
import os
import tempfile
import unittest

import numpy as np

from tests import test_lab_gate
from trading_agents import config
from trading_agents.lab import metrics
from trading_agents.lab.gate import judge

GOOD = dict(sharpe=1.4, trades=31, total_return=0.12, buy_and_hold_return=0.05)


def equity(sharpe, days=420, seed=0):
    """Made-up daily marks with exactly this yearly Sharpe ratio."""
    r = np.random.default_rng(seed).normal(0, 1, days)
    r = (r - r.mean()) / r.std() * 0.01 + sharpe / 365 ** 0.5 * 0.01
    return [10000.0] + list(10000 * np.exp(np.cumsum(r)))


class Luck(unittest.TestCase):
    def test_grows_with_the_number_of_final_tests(self):
        v = equity(1.5)
        one, ten, many = (metrics.chance_of_luck(v, n) for n in (1, 10, 360))
        self.assertAlmostEqual(one, 0.054, delta=0.01)       # 1.5 x sqrt(420 / 365) is 1.6 standard errors
        self.assertAlmostEqual(ten, 1 - (1 - one) ** 10)
        self.assertGreater(many, 0.99)

    def test_matches_how_often_no_edge_gets_that_far(self):
        rng = np.random.default_rng(1)
        r = rng.normal(0, 0.01, (4000, 10, 420))
        best = (r.mean(2) / r.std(2)).max(1) * 365 ** 0.5
        self.assertAlmostEqual(float((best >= 2.0).mean()), metrics.chance_of_luck(equity(2.0), 10), delta=0.03)

    def test_a_flat_line_proves_nothing(self):
        self.assertEqual(metrics.chance_of_luck([10000.0] * 50, 1), 1.0)


class Judge(unittest.TestCase):
    def test_a_fourth_rule_when_it_is_on(self):
        ok, reasons = judge(GOOD, luck=0.04, tests=12, max_luck=0.1)
        self.assertTrue(ok)
        self.assertEqual(reasons[3], dict(rule='luck', passed=True, value=0.04, threshold=0.1,
                                          text='4% chance that luck alone does this well in 12 final tests, at most 10% allowed'))
        ok, reasons = judge(GOOD, luck=0.62, tests=1, max_luck=0.1)
        self.assertFalse(ok)
        self.assertEqual(reasons[3]['text'], '62% chance that luck alone does this well in 1 final test, more than the 10% allowed')

    def test_off_by_default_in_code_and_on_in_the_ini(self):
        self.assertEqual(len(judge(GOOD)[1]), 3)
        self.assertEqual(config.LabSettings().gate_max_luck, 0.0)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'c.ini')
            for text, want in (('', 0.1), ('[lab]\ngate_max_luck = 0\n', 0.0)):
                with open(p, 'w', encoding='utf-8') as f:
                    f.write(text)
                self.assertEqual(config.load(p).lab.gate_max_luck, want)
            with open(p, 'w', encoding='utf-8') as f:
                f.write('[lab]\ngate_max_luck = 1.5\n')
            with self.assertRaisesRegex(ValueError, 'gate_max_luck'):
                config.load(p)


class InTheRooms(unittest.TestCase):
    def test_each_verdict_counts_the_final_tests_so_far(self):
        import dataclasses
        from unittest import mock
        real = config.LabSettings
        with mock.patch.object(config, 'LabSettings', lambda **kw: dataclasses.replace(real(**kw), gate_max_luck=0.3)):
            case = test_lab_gate.GateInTheRooms()
            case.setUp()
        try:
            verdicts = case.lab.gate.results()
            self.assertGreater(len(verdicts), 3)
            for n, v in enumerate(verdicts, 1):
                luck = v['reasons'][3]
                self.assertEqual(luck['rule'], 'luck')
                self.assertIn(f'in {n} final test', luck['text'])
                self.assertEqual(v['passed'], all(r['passed'] for r in v['reasons']))
        finally:
            case.tearDown()


if __name__ == '__main__':
    unittest.main()
