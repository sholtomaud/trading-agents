"""Money the owner puts in or takes out (POST /api/capital) and the owner's answers (GET /api/owner). Owner money
counts from the day it is recorded, as fund cash outside the floors; it is never trading income and never
rewrites a past day. Synthetic numbers exercise the rules only (AGENTS.md)."""
import datetime as dt
import unittest

from trading_agents.ceo import treasury as TR
from trading_agents.config import CostSettings
from trading_agents.models import Event, Owner, Treasury

from tests.test_ceo_api import COSTS, Base

D0 = dt.date(2026, 12, 1)
UTC = dt.timezone.utc


def series(values):
    return [(D0 + dt.timedelta(days=i), float(v)) for i, v in enumerate(values)]


class Flows(unittest.TestCase):
    def test_owner_money_moves_nav_from_its_day_and_is_not_income(self):
        flows = [dict(ts=dt.datetime(2026, 12, 3, 9, 0, tzinfo=UTC), usd=5000.0)]
        t = TR.build(series([100, 101, 102, 103]), capital=100.0, costs=CostSettings(), charges=[],
                     reserve_months=6.0, flows=flows)
        self.assertEqual([v for _, v in t.nav_series], [100.0, 101.0, 5102.0, 5103.0])
        self.assertAlmostEqual(t.nav, 5103.0)
        self.assertEqual([p['income'] for p in t.points], [1.0, 1.0, 1.0])
        self.assertAlmostEqual(t.owner_in, 5000.0)

    def test_a_flow_after_the_latest_mark_counts_now(self):
        flows = [dict(ts=dt.datetime(2026, 12, 10, tzinfo=UTC), usd=-50.0)]
        t = TR.build(series([100, 101]), capital=100.0, costs=CostSettings(), charges=[], reserve_months=6.0,
                     flows=flows)
        self.assertAlmostEqual(t.nav, 51.0)
        self.assertAlmostEqual(t.owner_out, 50.0)


class Api(Base):
    def test_owner_answers_on_golden(self):
        doc = Owner.model_validate(self.get(self.app(costs=COSTS), '/api/owner'))
        self.assertEqual([a.key for a in doc.answers], ['start', 'worth', 'add', 'salary', 'trading'])
        self.assertEqual(doc.answers[0].answer.split(' on ')[0], '$20,000')
        self.assertEqual(doc.flows, [])
        for a in doc.answers:
            self.assertNotIn('paper', (a.answer + a.why).lower())

    def test_putting_money_in_raises_nav_and_is_logged(self):
        app = self.app(costs=COSTS)
        before = Treasury.model_validate(self.get(app, '/api/treasury')).nav
        f = self.post(app, '/api/capital', dict(usd=2500, note='top-up'))
        self.assertEqual((f['usd'], f['note']), (2500.0, 'top-up'))
        after = Treasury.model_validate(self.get(app, '/api/treasury')).nav
        self.assertAlmostEqual(after - before, 2500.0, places=2)
        doc = Owner.model_validate(self.get(app, '/api/owner'))
        self.assertEqual([x.usd for x in doc.flows], [2500.0])
        self.assertIn('you put in $2,500', doc.answers[0].why)
        events = [Event.model_validate(e) for e in self.get(app, '/api/events?limit=50')]
        self.assertTrue(any(e.kind == 'owner_capital' and '$2,500' in e.message for e in events))

    def test_cannot_take_out_more_than_the_fund_has_or_nothing(self):
        app = self.app(costs=COSTS)
        self.post(app, '/api/capital', dict(usd=-10_000_000), status=422)
        self.post(app, '/api/capital', dict(usd=0), status=422)
        self.post(app, '/api/capital', dict(usd=-100, note='salary advance'))
