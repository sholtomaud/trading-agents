"""The treasury (ceo/treasury.py, work package 17): costs (real) against trading income (paper), reproduced
by hand. Synthetic equity exercises the arithmetic only; it is not a return (AGENTS.md)."""
import datetime as dt
import unittest

from trading_agents.ceo import treasury as TR
from trading_agents.config import CostSettings
from trading_agents.models import Treasury

D0 = dt.date(2026, 12, 1)
UTC = dt.timezone.utc


def day(i):
    return D0 + dt.timedelta(days=i)


def equity(values):
    return [(day(i), float(v)) for i, v in enumerate(values)]


COSTS = CostSettings(hosting_monthly=304.375, salary_monthly=3043.75, other_monthly=0.0, compute_monthly=0.0,
                     tokens_monthly_budget=60.0, tax_provision_rate=0.25)
# hosting 10/day, salary 100/day


class Arithmetic(unittest.TestCase):
    def test_daily_cash_flow_and_totals_by_hand(self):
        eq = equity([20000, 20200, 20100, 20500])          # income +200, -100, +400
        charges = [dict(ts=dt.datetime(2026, 12, 4, 9, tzinfo=UTC), kind='tokens', usd=5.0, what='assistant')]
        t = TR.build(eq, capital=20000.0, costs=COSTS, charges=charges, reserve_months=6.0)
        doc = Treasury.model_validate(t.api())
        self.assertEqual(doc.as_of, day(3))
        cf = doc.cash_flow
        self.assertEqual([p.date for p in cf], [day(1), day(2), day(3)])
        self.assertEqual([p.income for p in cf], [200.0, -100.0, 400.0])
        # tax provision: 25% of positive year-to-date income: 50, then 25 (a release of -25), then 125 (+100)
        self.assertAlmostEqual(cf[0].costs, 110 + 50)
        self.assertAlmostEqual(cf[1].costs, 110 - 25)
        self.assertAlmostEqual(cf[2].costs, 110 + 5 + 100)
        for p in cf:
            self.assertAlmostEqual(p.net, p.income - p.costs)
        self.assertAlmostEqual(doc.income_30d, 500.0)
        self.assertAlmostEqual(doc.costs_30d, 330 + 5 + 125)
        self.assertAlmostEqual(doc.net_cash_flow_30d, 500 - 460)
        self.assertAlmostEqual(doc.nav, 20500 - 460)
        self.assertEqual(doc.liquid, doc.nav)
        lines = {c.kind: c for c in doc.costs}
        self.assertEqual((lines['hosting'].source, lines['hosting'].monthly, lines['hosting'].last_30d),
                         ('config', 304.375, 30.0))
        self.assertAlmostEqual(lines['salary'].last_30d, 300.0)
        self.assertEqual((lines['tokens'].source, lines['tokens'].last_30d), ('metered', 5.0))
        self.assertAlmostEqual(lines['tax_provision'].last_30d, 125.0)
        self.assertEqual(lines['tax_provision'].source, 'estimate')
        # expected per month: fixed 3348.125, tokens 5 metered (over the last 30 days), tax 125 over the last 30 days
        self.assertAlmostEqual(doc.costs_monthly, 3348.125 + 5 + 125, places=2)
        self.assertAlmostEqual(doc.reserve_months, 6.0)
        self.assertAlmostEqual(doc.reserve_required, 6 * doc.costs_monthly, delta=0.05)
        self.assertAlmostEqual(doc.cost_ratio, doc.costs_monthly * 12 / doc.nav)
        self.assertAlmostEqual(doc.breakeven_return_pct, (3348.125 + 5) * 12 / (doc.nav * 0.75) * 100)
        self.assertIn('paper', doc.paper_note)

    def test_tokens_fall_back_to_the_budget_as_an_estimate(self):
        t = TR.build(equity([20000, 20000]), capital=20000.0, costs=COSTS, charges=[], reserve_months=6.0)
        tok = next(c for c in t.api()['costs'] if c['kind'] == 'tokens')
        self.assertEqual((tok['source'], tok['monthly'], tok['last_30d']), ('estimate', 60.0, 0.0))

    def test_tax_provision_resets_each_calendar_year(self):
        eq = [(dt.date(2026, 12, 30), 100.0), (dt.date(2026, 12, 31), 200.0), (dt.date(2027, 1, 1), 150.0),
              (dt.date(2027, 1, 2), 250.0)]
        c = CostSettings(tax_provision_rate=0.5)
        t = TR.build(eq, capital=100.0, costs=c, charges=[], reserve_months=0.0)
        self.assertEqual([p['costs'] for p in t.api()['cash_flow']], [50.0, 0.0, 25.0])  # 2027: -50 then +100, YTD 50

    def test_exchange_fees_are_shown_but_not_charged_twice(self):
        t = TR.build(equity([20000, 20100]), capital=20000.0, costs=CostSettings(), charges=[],
                     reserve_months=6.0, fees={day(1): 3.5})
        doc = t.api()
        fee = next(c for c in doc['costs'] if c['kind'] == 'exchange_fees')
        self.assertEqual((fee['source'], fee['last_30d']), ('trades', 3.5))
        self.assertIn('not added again', fee['label'])
        self.assertEqual(doc['costs_monthly'], 0.0)
        self.assertEqual(doc['costs_30d'], 0.0)

    def test_costs_after_the_last_mark_still_reduce_nav(self):
        late = [dict(ts=dt.datetime(2026, 12, 9, tzinfo=UTC), kind='tokens', usd=7.0, what='x')]
        t = TR.build(equity([20000, 20000]), capital=20000.0, costs=CostSettings(), charges=late, reserve_months=0)
        self.assertAlmostEqual(t.api()['nav'], 20000 - 7)
        self.assertIn('after', t.api()['paper_note'])

    def test_no_forward_day_yet(self):
        t = TR.build([], capital=20000.0, costs=COSTS, charges=[], reserve_months=6.0)
        doc = Treasury.model_validate(t.api())
        self.assertIsNone(doc.as_of)
        self.assertEqual(doc.cash_flow, [])
        self.assertEqual(doc.nav, 20000.0)
        self.assertEqual(doc.income_30d, 0.0)
        self.assertIn('no forward', doc.paper_note.lower())

    def test_nav_series_and_unset_costs(self):
        t = TR.build(equity([100, 110, 99]), capital=100.0, costs=CostSettings(), charges=[], reserve_months=6.0)
        self.assertEqual(t.nav_series, [(day(0), 100.0), (day(1), 110.0), (day(2), 99.0)])
        doc = t.api()
        self.assertIsNone(doc['cost_ratio'])  # placeholders: no ratio rather than a made-up 0
        self.assertIsNone(doc['breakeven_return_pct'])
        self.assertIn('[costs]', doc['paper_note'])
        self.assertEqual(TR.build(equity([100, -5]), capital=100.0, costs=COSTS, charges=[],
                                  reserve_months=6).api()['cost_ratio'], None)  # NAV at or under 0


class MonthlyPeriods(unittest.TestCase):
    def test_net_flow_by_30_day_period_newest_first(self):
        eq = equity([1000 + 10 * i for i in range(61)])
        t = TR.build(eq, capital=1000.0, costs=CostSettings(salary_monthly=30.4375 * 20), charges=[],
                     reserve_months=0)
        self.assertEqual([round(x, 6) for x in t.net_by_period(2)], [-300.0, -300.0])
        self.assertEqual(t.net_by_period(3)[2:], [])


if __name__ == '__main__':
    unittest.main()
