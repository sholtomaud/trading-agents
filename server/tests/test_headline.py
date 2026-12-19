"""The CEO headline and its alerts (ceo/headline.py, work package 19): five indicators in the plan's order,
statuses from the [ceo] thresholds, trends against the previous day, alerts raised and cleared.
Synthetic numbers exercise the rules only (AGENTS.md)."""
import dataclasses
import datetime as dt
import os
import shutil
import tempfile
import unittest

from trading_agents.ceo import headline as H
from trading_agents.ceo import treasury as TR
from trading_agents.ceo.store import CeoStore
from trading_agents.config import CeoSettings, CostSettings
from trading_agents.models import Alert, Indicator

D0 = dt.date(2026, 9, 1)
UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 19, 2, 0, tzinfo=UTC)
S = CeoSettings()
COSTS = CostSettings(hosting_monthly=100.0, salary_monthly=900.0)


def day(i):
    return D0 + dt.timedelta(days=i)


def series(values):
    return [(day(i), float(v)) for i, v in enumerate(values)]


def treasury(values, costs=COSTS):
    return TR.build(series(values), capital=float(values[0]) if values else 20000.0, costs=costs, charges=[],
                    reserve_months=6.0)


def forecast(median=14.0, p10=8.0, p90=None, p12=0.05, n=30):
    return dict(median_months=median, p10_months=p10, p90_months=p90, p_close_12m=p12, evidence_days=n,
                horizon_months=24)


def compute(t=None, f='default', bench=None, limit=0.1, directives=(), breaches=(), previous=None):
    t = t if t is not None else treasury([20000 + 50 * i for i in range(100)])
    return H.indicators(t, forecast() if f == 'default' else f, bench, limit, list(directives), list(breaches), S,
                        previous, min_days=14)


def by_key(xs):
    return {x['key']: x for x in xs}


class Shape(unittest.TestCase):
    def test_five_indicators_in_the_plans_order(self):
        xs = compute()
        self.assertEqual([x['key'] for x in xs], ['runway', 'net_cash_flow', 'drawdown', 'return_vs_benchmark',
                                                   'directives'])
        links = [x['link'] for x in xs]
        self.assertEqual(links, ['/ceo/runway', '/ceo/treasury', '/risk', '/', '/ceo/directives'])
        for x in xs:
            Indicator.model_validate(x)
            self.assertEqual(x['glossary'], x['key'])
            self.assertIsNone(x['trend'])
        self.assertTrue(by_key(xs)['runway']['paper'])


class Runway(unittest.TestCase):
    def test_statuses(self):
        cases = [(forecast(), 'ok'), (forecast(p12=0.25), 'warn'), (forecast(median=5.0, p12=0.1), 'warn'),
                 (forecast(p12=0.6), 'critical'), (forecast(median=2.0, p12=0.15), 'critical')]
        for f, want in cases:
            with self.subTest(f):
                self.assertEqual(by_key(compute(f=f))['runway']['status'], want)

    def test_texts(self):
        r = by_key(compute())['runway']
        self.assertEqual(r['value'], 14.0)
        self.assertEqual(r['value_text'], '14 months (8 to more than 24)')
        self.assertIn('5% chance of closing within 12 months', r['detail'])
        beyond = by_key(compute(f=forecast(median=None, p10=None, p12=0.0)))['runway']
        self.assertIsNone(beyond['value'])
        self.assertEqual(beyond['value_text'], 'More than 24 months')
        self.assertEqual(beyond['status'], 'ok')

    def test_unknown_without_a_forecast_or_without_costs(self):
        self.assertEqual(by_key(compute(f=None))['runway']['status'], 'unknown')
        t = treasury([20000] * 10, costs=CostSettings())
        r = by_key(compute(t=t))['runway']
        self.assertEqual(r['status'], 'unknown')
        self.assertIn('[costs]', r['detail'])


class CashFlow(unittest.TestCase):
    def test_negative_warns_and_two_periods_running_is_critical(self):
        up = by_key(compute(t=treasury([20000 + 50 * i for i in range(100)])))['net_cash_flow']
        self.assertEqual(up['status'], 'ok')
        self.assertAlmostEqual(up['value'], 30 * 50 - 30 * 1000 / 30.4375, places=1)
        # Flat income for the first 60 days, losing the last 30: one negative period ...
        t = treasury([20000 + 40 * i for i in range(70)] + [22760 + 0 * i for i in range(30)])
        self.assertEqual(by_key(compute(t=t))['net_cash_flow']['status'], 'warn')
        # ... and two negative 30-day periods running
        flat = treasury([20000] * 100)
        self.assertEqual(by_key(compute(t=flat))['net_cash_flow']['status'], 'critical')
        self.assertIn('paper', by_key(compute(t=flat))['net_cash_flow']['detail'])

    def test_unknown_without_days_or_costs(self):
        self.assertEqual(by_key(compute(t=treasury([])))['net_cash_flow']['status'], 'unknown')
        nc = by_key(compute(t=treasury([20000] * 5, costs=CostSettings())))['net_cash_flow']
        self.assertEqual(nc['status'], 'unknown')
        self.assertEqual(nc['value'], 0.0)


class Drawdown(unittest.TestCase):
    def test_share_of_the_limit(self):
        free = CostSettings()
        cases = [([100, 110, 107], 'ok'), ([100, 110, 104], 'warn'), ([100, 110, 100], 'critical')]
        for values, want in cases:
            with self.subTest(values):
                d = by_key(compute(t=treasury(values, costs=free), limit=0.1))['drawdown']
                self.assertEqual(d['status'], want)
                self.assertAlmostEqual(d['value'], (1 - values[-1] / 110) / 0.1)
                self.assertEqual(d['better'], 'down')
        d = by_key(compute(t=treasury([100, 110, 104], costs=free), limit=0.1))['drawdown']
        self.assertEqual(d['value_text'], '55% of the 10% limit')

    def test_unknown_without_marks(self):
        self.assertEqual(by_key(compute(t=treasury([])))['drawdown']['status'], 'unknown')


class Benchmark(unittest.TestCase):
    def test_trailing_buy_and_hold_warns(self):
        free = CostSettings()
        t = treasury([100 + i for i in range(120)], costs=free)
        ahead = by_key(compute(t=t, bench=series([100] * 120)))['return_vs_benchmark']
        self.assertEqual(ahead['status'], 'ok')
        start = 100 + 119 - 90
        self.assertAlmostEqual(ahead['value'], ((219 / start) - 1) * 100)
        self.assertIn('90 days', ahead['detail'])
        behind = by_key(compute(t=t, bench=series([100 + 3 * i for i in range(120)])))['return_vs_benchmark']
        self.assertEqual(behind['status'], 'warn')
        self.assertLess(behind['value'], 0)

    def test_short_history_uses_since_inception_and_no_benchmark_is_unknown(self):
        free = CostSettings()
        t = treasury([100, 101, 102], costs=free)
        x = by_key(compute(t=t, bench=series([100, 100, 100])))['return_vs_benchmark']
        self.assertIn('2 days', x['detail'])
        self.assertIn('Sharpe needs 14 days', x['detail'])
        self.assertEqual(by_key(compute(t=t, bench=None))['return_vs_benchmark']['status'], 'unknown')


class Directives(unittest.TestCase):
    def test_breaches(self):
        sol = dict(id=1, type='solvency', active=True, enforced=True)
        ban = dict(id=2, type='symbol_ban', active=True, enforced=True)
        note = dict(id=3, type='note', active=True, enforced=False)
        ok = by_key(compute(directives=[sol, ban, note]))['directives']
        self.assertEqual((ok['status'], ok['value'], ok['value_text']), ('ok', 0, '2 in force, none breached'))
        warn = by_key(compute(directives=[sol, ban], breaches=[dict(directive_id=2, message='x')]))['directives']
        self.assertEqual((warn['status'], warn['value']), ('warn', 1))
        crit = by_key(compute(directives=[sol, ban], breaches=[dict(directive_id=1, message='NAV under reserve')]))
        self.assertEqual(crit['directives']['status'], 'critical')
        self.assertIn('NAV under reserve', crit['directives']['detail'])
        none = by_key(compute())['directives']
        self.assertEqual((none['status'], none['value_text']), ('ok', 'None in force'))


class Trends(unittest.TestCase):
    def test_against_the_previous_snapshot(self):
        xs = compute(previous={'runway': 12.0, 'net_cash_flow': 1e9, 'drawdown': None, 'directives': 0})
        k = by_key(xs)
        self.assertEqual(k['runway']['trend'], 'up')
        self.assertEqual(k['net_cash_flow']['trend'], 'down')
        self.assertIsNone(k['drawdown']['trend'])
        self.assertEqual(k['directives']['trend'], 'flat')
        self.assertEqual(H.snapshot(xs)['runway'], 14.0)
        beyond = compute(f=forecast(median=None, p10=None, p12=0.0), previous={'runway': 20.0})
        self.assertEqual(by_key(beyond)['runway']['trend'], 'up')  # beyond the horizon counts as the horizon


class Alerts(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ta-alerts-')
        self.store = CeoStore(os.path.join(self.dir, 'ceo.sqlite3'))

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.dir, True)

    def test_raised_on_entry_changed_on_level_cleared_on_exit(self):
        warn = compute(f=forecast(p12=0.25))
        raised, cleared = H.update_alerts(self.store, warn, NOW)
        self.assertEqual([(a['indicator'], a['level']) for a in raised], [('runway', 'warn')])
        self.assertEqual(H.update_alerts(self.store, warn, NOW), ([], []))  # once per entry
        crit = compute(f=forecast(p12=0.7))
        later = NOW + dt.timedelta(hours=1)
        raised, cleared = H.update_alerts(self.store, crit, later)
        self.assertEqual([(a['indicator'], a['level']) for a in raised], [('runway', 'critical')])
        self.assertEqual([a['level'] for a in cleared], ['warn'])
        self.assertEqual([a['level'] for a in H.alerts(self.store, open_only=True)], ['critical'])
        raised, cleared = H.update_alerts(self.store, compute(), later + dt.timedelta(hours=1))
        self.assertEqual((raised, [a['level'] for a in cleared]), ([], ['critical']))
        everything = H.alerts(self.store)
        self.assertEqual(len(everything), 2)
        for a in everything:
            Alert.model_validate(a)
            self.assertIsNotNone(a['cleared_at'])
        self.assertIn('Runway', everything[0]['message'])


if __name__ == '__main__':
    unittest.main()
