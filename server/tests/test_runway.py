"""The Bayesian runway forecast (ceo/runway.py, work package 18).

Synthetic return series exercise the mechanics only (more evidence narrows the band, costs close the
fund, a seed fixes the output). Nothing computed on them is a return or a forecast of one (AGENTS.md).
"""
import dataclasses
import datetime as dt
import math
import unittest

import numpy as np

from trading_agents.ceo import runway as R
from trading_agents.config import CeoSettings
from trading_agents.models import RunwayForecast

RUN_AT = dt.datetime(2026, 12, 19, 1, 0, tzinfo=dt.timezone.utc)
FAST = CeoSettings(paths=400)


def synthetic(n, mean=0.0, vol=0.01, seed=3):
    return list(np.random.default_rng(seed).normal(mean, vol, n))


class Posterior(unittest.TestCase):
    def test_no_data_is_the_prior(self):
        p = R.posterior([], prior_days=30, prior_vol_annual=0.6)
        self.assertEqual((p.n, p.m, p.kappa), (0, 0.0, 30.0))
        # E[sigma^2] = b / (a - 1): the prior's daily variance, near (0.6 / sqrt(365))^2
        self.assertAlmostEqual(math.sqrt(p.b / (p.a - 1)), 0.6 / math.sqrt(365), delta=0.003)

    def test_conjugate_update(self):
        x = [0.01, -0.02, 0.005, 0.0]
        p = R.posterior(x, prior_days=10, prior_vol_annual=0.5)
        n, xbar = 4, sum(x) / 4
        self.assertEqual(p.n, 4)
        self.assertAlmostEqual(p.kappa, 14)
        self.assertAlmostEqual(p.m, n * xbar / 14)          # shrunk toward zero edge
        self.assertAlmostEqual(p.a, 5 + 2)
        ss = sum((v - xbar) ** 2 for v in x)
        s0 = 0.5 / math.sqrt(365)
        self.assertAlmostEqual(p.b, 5 * s0 ** 2 + ss / 2 + 10 * n * xbar ** 2 / (2 * 14))

    def test_mean_is_shrunk_toward_zero_and_learns_with_evidence(self):
        few = R.posterior(synthetic(10, mean=0.004), prior_days=30, prior_vol_annual=0.6)
        many = R.posterior(synthetic(1000, mean=0.004), prior_days=30, prior_vol_annual=0.6)
        self.assertLess(abs(few.m), 0.004)
        self.assertAlmostEqual(many.m, 0.004, delta=0.001)
        self.assertLess(many.mean_sd(), few.mean_sd())


class GainProbability(unittest.TestCase):
    def test_t_cdf(self):
        self.assertAlmostEqual(R.t_cdf(0.0, 4), 0.5)
        self.assertAlmostEqual(R.t_cdf(2.132, 4), 0.95, places=3)
        self.assertAlmostEqual(R.t_cdf(-2.132, 4), 0.05, places=3)
        self.assertAlmostEqual(R.t_cdf(1.96, 1e6), 0.975, places=3)

    def test_deeper_loss_and_shorter_horizon_lower_the_chance_of_a_gain(self):
        p = R.posterior(synthetic(60, mean=0.0, vol=0.01), prior_days=30, prior_vol_annual=0.6)
        shallow = R.p_gain(p, log_value=math.log(0.98), days=365)
        deep = R.p_gain(p, log_value=math.log(0.70), days=365)
        short = R.p_gain(p, log_value=math.log(0.98), days=5)
        self.assertLess(deep, shallow)
        self.assertLess(short, shallow)
        self.assertLess(shallow, 0.5)  # zero edge: a holding in a loss is less likely than not to recover
        self.assertGreater(R.p_gain(p, log_value=math.log(1.05), days=30), 0.5)


class Forecast(unittest.TestCase):
    def run_(self, returns, nav=20000.0, fixed=0.0, variable=0.0, settings=FAST, **kw):
        return R.forecast(returns, nav=nav, fixed_monthly=fixed, variable_monthly=variable, settings=settings,
                          run_at=RUN_AT, **kw)

    def test_shape_matches_the_model(self):
        f = RunwayForecast.model_validate(self.run_(synthetic(30), fixed=500.0))
        self.assertEqual(f.horizon_months, 24)
        self.assertEqual(f.paths, 400)
        self.assertEqual(f.evidence_days, 30)
        self.assertEqual([b.month for b in f.band], list(range(25)))
        self.assertEqual(f.band[0].p50, 20000.0)
        for b in f.band:
            self.assertLessEqual(b.p10, b.p50)
            self.assertLessEqual(b.p50, b.p90)
        self.assertIn('30', f.note)
        self.assertIn('zero', f.prior)

    def test_a_fixed_seed_gives_identical_output(self):
        a = self.run_(synthetic(20), fixed=800.0, variable=100.0)
        b = self.run_(synthetic(20), fixed=800.0, variable=100.0)
        self.assertEqual(a, b)
        c = self.run_(synthetic(20), fixed=800.0, variable=100.0, settings=dataclasses.replace(FAST, seed=1))
        self.assertNotEqual(a['band'], c['band'])

    def test_more_evidence_narrows_the_band(self):
        widths = []
        for n in (5, 60, 720):
            f = self.run_(synthetic(n, mean=0.0, vol=0.01), fixed=200.0)
            end = f['band'][-1]
            widths.append(end['p90'] - end['p10'])
        self.assertGreater(widths[0], widths[1])
        self.assertGreater(widths[1], widths[2])

    def test_zero_costs_and_a_positive_edge_never_close(self):
        f = self.run_(synthetic(2000, mean=0.002, vol=0.005))
        self.assertEqual(f['p_close_12m'], 0.0)
        self.assertIsNone(f['median_months'])
        self.assertIsNone(f['p10_months'])
        self.assertIsNone(f['p90_months'])

    def test_huge_costs_close_fast(self):
        f = self.run_(synthetic(60), nav=20000.0, fixed=10000.0)
        self.assertEqual(f['p_close_12m'], 1.0)
        self.assertLess(f['median_months'], 2.0)
        self.assertLessEqual(f['p10_months'], f['median_months'])
        self.assertLessEqual(f['median_months'], f['p90_months'])

    def test_already_below_the_close_level_closes_at_once(self):
        f = self.run_([], nav=500.0, fixed=1000.0)
        self.assertEqual((f['median_months'], f['p_close_12m']), (0.0, 1.0))

    def test_costs_shorten_the_runway(self):
        lo = self.run_(synthetic(60), nav=20000.0, fixed=1500.0)
        hi = self.run_(synthetic(60), nav=20000.0, fixed=3000.0)
        self.assertLess(hi['median_months'], lo['median_months'])

    def test_note_says_little_evidence_means_a_wide_band(self):
        f = self.run_(synthetic(5), fixed=100.0)
        self.assertIn('wide', f['note'])
        g = self.run_([], fixed=100.0)
        self.assertEqual(g['evidence_days'], 0)
        self.assertIn('prior', g['note'])


if __name__ == '__main__':
    unittest.main()


class EdgePrior(unittest.TestCase):
    """The prior's sceptical weight on the mean, set by the spread of the annual edge it allows."""

    def test_kappa_from_the_edge_spread(self):
        p = R.posterior([], prior_days=30, prior_vol_annual=0.6, prior_edge_annual=0.5)
        s0 = 0.6 / math.sqrt(365)
        self.assertAlmostEqual(p.kappa, (s0 / (0.5 / 365)) ** 2)
        self.assertAlmostEqual(p.a, 15.0)  # the volatility's weight stays prior_days

    def test_a_tighter_edge_prior_narrows_the_band_and_learns_more_slowly(self):
        x = synthetic(30, mean=0.003)
        loose = R.posterior(x, prior_days=30, prior_vol_annual=0.6)
        tight = R.posterior(x, prior_days=30, prior_vol_annual=0.6, prior_edge_annual=0.5)
        self.assertLess(abs(tight.m), abs(loose.m))
        f_loose = R.forecast(x, nav=20000.0, fixed_monthly=0.0, variable_monthly=0.0, run_at=RUN_AT,
                             settings=dataclasses.replace(FAST, prior_edge_annual=0.0))
        f_tight = R.forecast(x, nav=20000.0, fixed_monthly=0.0, variable_monthly=0.0, run_at=RUN_AT,
                             settings=dataclasses.replace(FAST, prior_edge_annual=0.5))
        w = lambda f: f['band'][-1]['p90'] - f['band'][-1]['p10']  # noqa: E731
        self.assertLess(w(f_tight), w(f_loose))
        self.assertIn('50%', f_tight['prior'])
