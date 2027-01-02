"""When the fund can pay its CEO (sims/pay.py): tax, the steps of pay, and the same funds with more money invested."""
import dataclasses
import tempfile
import unittest

import numpy as np

from tests.test_sims_training import history, settings
from trading_agents import config
from trading_agents.ceo.treasury import MONTH_DAYS
from trading_agents.config import PaySettings
from trading_agents.sims import engine, pay
from trading_agents.sims.plan import SimPlan


def steady(yearly, days=365, funds=3):
    """Funds that gain the same every day."""
    return np.full((funds, days), (1 + yearly) ** (1 / 365))


class Tax(unittest.TestCase):
    def test_australian_resident_rates_of_2026_27(self):
        p = PaySettings()
        # 4,020 on the first 45,000, 31,020 on the first 135,000, 51,370 on the first 190,000, and the 2% levy.
        for gross, due in ((18_200, 0), (45_000, 4_020), (135_000, 31_020), (190_000, 51_370), (200_000, 55_870)):
            with self.subTest(gross):
                self.assertAlmostEqual(pay.tax(gross, p), due + 0.02 * gross, places=6)

    def test_the_salary_behind_an_amount_after_tax(self):
        p = PaySettings()
        gross = pay.before_tax(100_000, p)
        self.assertAlmostEqual(gross, (100_000 - 9_480) / 0.68, places=2)
        self.assertAlmostEqual(gross - pay.tax(gross, p), 100_000, places=2)

    def test_currency_and_tax_are_settings(self):
        def load(text):
            with tempfile.NamedTemporaryFile('w', suffix='.ini') as f:
                f.write(f'[pay]\n{text}\n')
                f.flush()
                return config.load(f.name).pay
        p = load('currency = usd\nusd_rate = 1\ntax_brackets = 0: 0.1, 50000: 0.2\nlevy = 0')
        self.assertEqual((p.currency, p.usd_rate, p.tax_brackets), ('USD', 1.0, ((0.0, 0.1), (50_000.0, 0.2))))
        self.assertAlmostEqual(pay.tax(60_000, p), 7_000)
        for bad in ('usd_rate = 0', 'currency = dollars', 'tax_brackets = 0', 'tax_brackets = 5: 0.1', 'tax_brackets = 0: 0.1, 0: 0.2',
                    'tax_brackets = 0: 0.99', 'levy = -1', 'goal_after_tax = 0', 'usd_rate = nan'):
            with self.subTest(bad), self.assertRaisesRegex(ValueError, r'\[pay\]'):
                load(bad)


class Steps(unittest.TestCase):
    PAYS = [1000.0, 2000.0, 3000.0, 4000.0]

    def test_hosting_comes_first_and_pay_waits_for_profit(self):
        step, left = pay.live(steady(0.0), 20_000, 100, self.PAYS, 6, 1)
        self.assertEqual(list(step), [-1] * 3)
        self.assertAlmostEqual(left[0], 20_000 - 100 * 365 / MONTH_DAYS, places=4)
        step, left = pay.live(steady(0.10), 20_000, 100, self.PAYS, 6, 1)      # 2,000 a year pays hosting, not a CEO
        self.assertEqual(list(step), [0] * 3)
        self.assertGreater(left[0], 20_000)

    def test_pay_goes_up_one_step_a_month_when_profit_covers_the_reserve(self):
        g = steady(0.5)
        reached = [int(pay.live(g[:, :d], 1_000_000, 100, self.PAYS, 6, 1)[0][0]) for d in (29, 30, 60, 90, 120, 365)]
        self.assertEqual(reached, [0, 1, 2, 3, 4, 4])

    def test_pay_goes_down_when_profit_runs_low_and_stops_before_the_money_invested(self):
        g = np.concatenate([steady(0.5, 60), np.ones((3, 305))], axis=1)       # two good months, then nothing
        pays = [10_000.0, 20_000.0, 30_000.0, 40_000.0]
        self.assertEqual(int(pay.live(g[:, :60], 1_000_000, 100, pays, 6, 1)[0][0]), 1)
        after, left = pay.live(g, 1_000_000, 100, pays, 6, 1)
        self.assertEqual(int(after[0]), 0)
        self.assertGreater(left[0], 1_000_000)

    def test_a_fund_that_closed_pays_nothing_and_stops_losing(self):
        step, left = pay.live(steady(-0.9), 1_000, 100, self.PAYS, 6, 1)
        self.assertEqual(int(step[0]), -1)
        self.assertTrue(0 < left[0] < 100)

    def test_the_tax_provision_comes_off_the_profit(self):
        free, _ = pay.live(steady(0.07), 1_000_000, 100, self.PAYS, 6, 1)
        taxed, _ = pay.live(steady(0.07), 1_000_000, 100, self.PAYS, 6, 1, 0.5)
        self.assertGreater(int(free[0]), int(taxed[0]))


class Answer(unittest.TestCase):
    def ask(self, yearly, goal=100_000):
        t = np.cumprod(np.concatenate([np.full((4, 1), 20_000.0), steady(yearly, funds=4)], axis=1), axis=1)
        return pay.answer(t, 20_000, goal, PaySettings(), 100, 6, 1, 0.0)

    def test_the_money_needed_is_a_years_bill_over_a_years_gain(self):
        a = self.ask(0.10)
        self.assertAlmostEqual(a['yearly_gain'], 0.10, places=5)
        self.assertAlmostEqual(a['steps'][0]['needed'], 12_000, delta=1)
        full = a['steps'][-1]
        self.assertAlmostEqual(full['monthly_usd'], full['before_tax'] * 0.65 / 12, places=1)
        self.assertAlmostEqual(full['needed'], 12 * (100 + full['monthly_usd']) / 0.10, delta=20)
        self.assertEqual([s['after_tax'] for s in a['steps']], [0, 25_000, 50_000, 75_000, 100_000])

    def test_no_amount_is_enough_when_trading_loses(self):
        a = self.ask(-0.01)
        self.assertEqual({s['needed'] for s in a['steps']}, {None})
        self.assertEqual({n for r in a['rows'] for n in r['funds']}, {0})

    def test_more_pay_is_never_reached_by_more_funds(self):
        for r in self.ask(0.10)['rows']:
            self.assertEqual(r['funds'], sorted(r['funds'], reverse=True))
        self.assertEqual([r['invested'] for r in self.ask(0.10)['rows']][:2], [20_000, 100_000])


class Hosting(unittest.TestCase):
    def test_hosting_is_judged_without_any_pay(self):
        """Good months pay the CEO, then a slow loss: with pay taken out the fund ends below the money invested, without it above."""
        g = np.concatenate([steady(0.5, 150, 1), steady(-0.2, 215, 1)], axis=1)
        t = np.cumprod(np.concatenate([np.full((1, 1), 20_000.0), g], axis=1), axis=1)
        a = pay.answer(t, 20_000, 400_000, PaySettings(), 100, 2, 1, 0.0)
        row = next(r for r in a['rows'] if r['invested'] == 1_000_000)
        self.assertLess(row['left'], 1_000_000)
        self.assertEqual(row['funds'], [1, 0, 0, 0, 0])


class Size(unittest.TestCase):
    def test_a_fund_with_ten_times_the_money_gains_the_same_percent(self):
        """What lets one simulated fund stand for the same fund with more money."""
        h, s = history(), settings()
        big = dataclasses.replace(s, fund=dataclasses.replace(s.fund, directional_capital=s.fund.directional_capital * 10,
                                                              market_neutral_capital=s.fund.market_neutral_capital * 10))
        plan = SimPlan(runs=1, days=60, randomness=0.25, warmup_days=240, train_days=30, validation_days=30, test_days=30)
        import datetime as dt
        curves = []
        for x in (s, big):
            r = engine.trade(h, plan, x, 5, dt.date(2027, 1, 1), [], (195, 260))['replay']
            t = np.array(r['nav_if_kept_open']) + np.array(r['costs'])
            curves.append(t / t[0])
        self.assertGreater(np.ptp(curves[0]), 0)
        np.testing.assert_allclose(curves[0], curves[1], atol=2e-6)


if __name__ == '__main__':
    unittest.main()
