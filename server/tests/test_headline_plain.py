"""The CEO's headline in words a CEO reads at a glance (ceo/headline.py): no costs entered reads as "Costs not
set" rather than a runway or a cash flow, and a benchmark gap on a few weeks reads as "Too early" rather than
"On track". Synthetic numbers exercise the wording only (AGENTS.md)."""
import datetime as dt
import unittest

from trading_agents.ceo import headline as H
from trading_agents.ceo import treasury as TR
from trading_agents.config import CeoSettings, CostSettings
from trading_agents.models import Indicator

D0 = dt.date(2026, 12, 1)
S = CeoSettings()


def series(values):
    return [(D0 + dt.timedelta(days=i), float(v)) for i, v in enumerate(values)]


def treasury(values, costs=CostSettings()):
    return TR.build(series(values), capital=float(values[0]), costs=costs, charges=[], reserve_months=6.0)


def forecast():
    return dict(median_months=None, p10_months=None, p90_months=None, p_close_12m=0.0, evidence_days=21,
                horizon_months=24)


def compute(t, bench=None, judge_days=90):
    xs = H.indicators(t, forecast(), bench, 0.1, [], [], S, None, min_days=14, judge_days=judge_days)
    for x in xs:
        Indicator.model_validate(x)
    return {x['key']: x for x in xs}


FLAT = [20000 - i * 0.6 for i in range(22)]          # 21 nearly flat days
BTC_FALLING = series([100 * (1 - 0.012 * i) for i in range(22)])


class NoCosts(unittest.TestCase):
    def test_runway_without_costs_says_costs_not_set_not_more_than_24_months(self):
        r = compute(treasury(FLAT))['runway']
        self.assertEqual(r['value_text'], 'Costs not set')
        self.assertEqual(r['status_text'], 'Needs costs')
        self.assertNotIn('.ini', r['detail'])
        self.assertIn('[costs]', r['detail'])

    def test_cash_flow_without_costs_is_not_shown_as_a_cash_flow(self):
        c = compute(treasury(FLAT))['net_cash_flow']
        self.assertEqual(c['value_text'], 'Costs not set')
        self.assertEqual(c['status'], 'unknown')
        self.assertEqual(c['status_text'], 'Needs costs')
        self.assertIn('paper trading', c['detail'])
        self.assertIn('not a cash flow', c['detail'])


class TooEarly(unittest.TestCase):
    def test_a_few_weeks_ahead_of_a_falling_btc_is_too_early_not_on_track(self):
        b = compute(treasury(FLAT), bench=BTC_FALLING)['return_vs_benchmark']
        self.assertEqual(b['status'], 'unknown')
        self.assertEqual(b['status_text'], 'Too early')
        self.assertTrue(b['value_text'].startswith('Fund '))
        self.assertIn('vs BTC', b['value_text'])
        self.assertIn('21 of 90 forward days', b['detail'])
        self.assertNotIn('Sharpe \u2212', b['detail'])

    def test_after_the_judging_period_the_status_comes_back(self):
        b = compute(treasury(FLAT), bench=BTC_FALLING, judge_days=14)['return_vs_benchmark']
        self.assertEqual(b['status'], 'ok')
        self.assertIsNone(b['status_text'])

    def test_other_indicators_have_no_status_text(self):
        xs = compute(treasury(FLAT, costs=CostSettings(hosting_monthly=100.0)), bench=BTC_FALLING)
        self.assertIsNone(xs['drawdown']['status_text'])
        self.assertIsNone(xs['runway']['status_text'])


if __name__ == '__main__':
    unittest.main()
