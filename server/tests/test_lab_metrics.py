"""Lab metrics: the vendored report's Sharpe, drawdown and deflated Sharpe, plus buy-and-hold net of costs.

The equity curves here are synthetic plumbing inputs, not evidence of anything (AGENTS.md).
"""
import math
import unittest

import numpy as np

from trading_agents.lab import metrics as M
from trading_agents.lab.types import Costs
from trading_agents.lab.vendored import report


def curve(seed, n=400, drift=0.0005, vol=0.02):
    rng = np.random.default_rng(seed)
    return 10000 * np.exp(np.cumsum(np.r_[0, rng.normal(drift, vol, n)]))


class Vendored(unittest.TestCase):
    def test_sharpe_and_drawdown_are_the_report_functions(self):
        v = curve(1)
        m = M.summarise(v)
        self.assertEqual(m['sharpe'], report().sharpe(v))
        self.assertEqual(m['max_dd'], report().max_drawdown(v))
        self.assertAlmostEqual(m['total_return'], v[-1] / v[0] - 1)
        self.assertAlmostEqual(m['cagr'], (v[-1] / v[0]) ** (365 / (len(v) - 1)) - 1)
        self.assertEqual(m['days'], len(v) - 1)

    def test_deflated_sharpe_is_the_report_function(self):
        v = curve(2)
        p, sr0 = M.deflated_sharpe(v, 50, 0.002)
        self.assertEqual((p, sr0), report().deflated_sharpe(v, 50, 0.002))

    def test_daily_sharpe_matches_what_deflated_sharpe_uses(self):
        v = curve(3)
        r = np.log(v[1:] / v[:-1])
        self.assertAlmostEqual(M.summarise(v)['sharpe_daily'], r.mean() / r.std())

    def test_more_trials_lower_the_deflated_probability(self):
        v = curve(4, drift=0.002)
        self.assertGreater(M.deflated_sharpe(v, 2, 0.001)[0], M.deflated_sharpe(v, 5000, 0.001)[0])

    def test_accepts_dated_points(self):
        pts = [['2026-01-01', 100.0], ['2026-01-02', 110.0], ['2026-01-03', 99.0]]
        m = M.summarise(pts)
        self.assertAlmostEqual(m['total_return'], -0.01)
        self.assertAlmostEqual(m['max_dd'], 0.1)


class Trades(unittest.TestCase):
    def test_counts_wins_and_fees_from_trades(self):
        trades = [dict(pnl=5.0, fee=1.0), dict(pnl=-2.0, fee=1.0), dict(pnl=None, fee=0.5)]
        m = M.summarise(curve(5), trades)
        self.assertEqual(m['trades'], 3)
        self.assertAlmostEqual(m['win_rate'], 0.5)
        self.assertAlmostEqual(m['fees'], 2.5)

    def test_no_closed_trades_has_no_win_rate(self):
        self.assertIsNone(M.summarise(curve(6))['win_rate'])

    def test_funding_is_netted_from_the_win(self):
        m = M.summarise(curve(7), [dict(pnl=1.0, fee=0.1, funding=2.0)])
        self.assertEqual(m['win_rate'], 0.0)
        self.assertAlmostEqual(m['funding'], 2.0)


class BuyAndHold(unittest.TestCase):
    def test_flat_price_loses_two_sides_of_costs(self):
        c = Costs(fee=0.001, slippage=0.0002)
        eq = M.buy_and_hold([50.0] * 10, c)
        self.assertAlmostEqual(eq[-1] / eq[0], 1 - 2 * 0.0012)
        self.assertEqual(eq[0], 10000.0)

    def test_scale_multiplies_costs(self):
        eq = M.buy_and_hold([50.0, 50.0], Costs(fee=0.001, slippage=0.0002, scale=2.0))
        self.assertAlmostEqual(eq[-1] / eq[0], 1 - 4 * 0.0012)

    def test_summary_reports_buy_and_hold_on_the_same_window(self):
        prices = np.linspace(100, 120, 30)
        m = M.summarise(curve(8, n=29), benchmark_prices=prices, costs=Costs())
        bh = M.buy_and_hold(prices, Costs())
        self.assertAlmostEqual(m['buy_and_hold_return'], bh[-1] / bh[0] - 1)
        self.assertEqual(m['buy_and_hold_sharpe'], report().sharpe(np.asarray(bh)))
        self.assertTrue(math.isfinite(m['buy_and_hold_max_dd']))


if __name__ == '__main__':
    unittest.main()
