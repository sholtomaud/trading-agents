"""GET /api/headline, /api/treasury, /api/runway, /api/alerts, /api/directives, /api/glossary and POST
/api/directives on the golden fixtures (docs/ceo-plan.md, work packages 17 to 20 and 24).

The golden fund is paper: seeds only, 13 forward days or fewer, so nothing is ranked yet and the
traders hold cash. Costs are the .ini's placeholders unless a test sets them.
"""
import datetime as dt
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from trading_agents import config
from trading_agents.app import create_app
from trading_agents.lab import work
from trading_agents.models import (Alert, Directive, DirectiveState, Event, Fund, GlossaryEntry, Headline,
                                   RunwayHistory, Treasury)
from trading_agents.source import RunDirSource

from tests.helpers import GOLDEN

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
COSTS = config.CostSettings(hosting_monthly=304.375, salary_monthly=3043.75)   # 10 + 100 a day
FAST = config.CeoSettings(paths=300)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ta-ceo-api-')
        work.clear_cache()
        self.now = NOW

    def tearDown(self):
        work.clear_cache()
        shutil.rmtree(self.dir, True)

    def app(self, **kw):
        kw.setdefault('ceo', FAST)
        s = config.Settings(data_dir=self.dir, runs_dir=GOLDEN, **kw)
        app = create_app(s, RunDirSource(s.runs_dir))
        app.state.ctx.fund.clock = lambda: self.now
        app.state.ctx.ceo.clock = lambda: self.now
        return app

    def get(self, app, path, status=200):
        r = TestClient(app).get(path)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def post(self, app, path, body=None, status=201):
        r = TestClient(app).post(path, json=body)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()


class Placeholders(Base):
    def test_every_endpoint_answers_with_the_lab_off(self):
        app = self.app()
        self.assertIsNotNone(app.state.ctx.ceo)
        h = Headline.model_validate(self.get(app, '/api/headline'))
        self.assertEqual(h.as_of, dt.date(2026, 12, 15))
        self.assertEqual([i.key for i in h.indicators],
                         ['runway', 'net_cash_flow', 'drawdown', 'return_vs_benchmark', 'directives'])
        self.assertIn('paper', h.paper_note.lower())
        t = Treasury.model_validate(self.get(app, '/api/treasury'))
        self.assertEqual(t.as_of, dt.date(2026, 12, 15))
        RunwayHistory.model_validate(self.get(app, '/api/runway'))
        [Alert.model_validate(a) for a in self.get(app, '/api/alerts')]
        DirectiveState.model_validate(self.get(app, '/api/directives'))
        g = [GlossaryEntry.model_validate(x) for x in self.get(app, '/api/glossary')]
        self.assertIn('runway', {x.key for x in g})

    def test_golden_values_with_placeholder_costs(self):
        app = self.app()
        fund = Fund.model_validate(self.get(app, '/api/fund'))
        t = Treasury.model_validate(self.get(app, '/api/treasury'))
        self.assertAlmostEqual(t.nav, fund.equity_now)   # no costs charged
        self.assertEqual(t.costs_monthly, 0.0)
        self.assertIsNone(t.cost_ratio)
        self.assertIn('[costs]', t.paper_note)
        self.assertTrue(t.cash_flow)
        self.assertTrue(all(p.costs == 0.0 and p.net == p.income for p in t.cash_flow))
        h = {i.key: i for i in Headline.model_validate(self.get(app, '/api/headline')).indicators}
        self.assertEqual(h['runway'].status, 'unknown')
        self.assertEqual(h['net_cash_flow'].status, 'unknown')
        self.assertEqual(h['directives'].status, 'ok')
        self.assertIn(h['drawdown'].status, ('ok', 'warn', 'critical'))
        r = RunwayHistory.model_validate(self.get(app, '/api/runway'))
        self.assertIsNotNone(r.latest)
        self.assertEqual(r.latest.paths, 300)


class WithCosts(Base):
    def test_costs_are_charged_daily_and_the_runway_is_forecast_once_a_day(self):
        app = self.app(costs=COSTS)
        t = Treasury.model_validate(self.get(app, '/api/treasury'))
        days = len(t.cash_flow)
        self.assertGreater(days, 5)
        self.assertAlmostEqual(t.costs_30d, 110.0 * min(days, 30), places=4)
        self.assertAlmostEqual(t.costs_monthly, 304.375 + 3043.75)
        self.assertAlmostEqual(t.reserve_months, 6.0)
        self.assertAlmostEqual(t.reserve_required, 6 * (304.375 + 3043.75))
        fund = Fund.model_validate(self.get(app, '/api/fund'))
        self.assertAlmostEqual(t.nav, fund.equity_now - 110.0 * days, places=4)
        h = {i.key: i for i in Headline.model_validate(self.get(app, '/api/headline')).indicators}
        self.assertNotEqual(h['runway'].status, 'unknown')
        self.assertIsNotNone(h['runway'].value)
        first = RunwayHistory.model_validate(self.get(app, '/api/runway'))
        self.assertEqual(first.history, [])
        self.get(app, '/api/headline')
        self.assertEqual(RunwayHistory.model_validate(self.get(app, '/api/runway')).history, [])  # still one run today
        self.now = NOW + dt.timedelta(days=1)
        self.get(app, '/api/headline')
        again = RunwayHistory.model_validate(self.get(app, '/api/runway'))
        self.assertEqual(len(again.history), 1)
        self.assertEqual(again.history[0].band, [])
        self.assertEqual(again.latest.band, first.latest.band)  # same inputs, same seed

    def test_forecast_is_deterministic_across_servers(self):
        a = self.get(self.app(costs=COSTS), '/api/runway')['latest']
        self.tearDown()
        self.setUp()
        b = self.get(self.app(costs=COSTS), '/api/runway')['latest']
        self.assertEqual({k: v for k, v in a.items() if k != 'run_at'}, {k: v for k, v in b.items() if k != 'run_at'})

    def test_trend_compares_with_the_previous_day(self):
        app = self.app(costs=COSTS)
        h1 = Headline.model_validate(self.get(app, '/api/headline'))
        self.assertTrue(all(i.trend is None for i in h1.indicators))
        self.now = NOW + dt.timedelta(days=1)
        h2 = {i.key: i for i in Headline.model_validate(self.get(app, '/api/headline')).indicators}
        self.assertEqual(h2['directives'].trend, 'flat')
        self.assertEqual(h2['drawdown'].trend, 'flat')


class Directives(Base):
    def test_issue_list_revoke(self):
        app = self.app()
        d = Directive.model_validate(self.post(app, '/api/directives', {
            'type': 'family_ban', 'params': {'families': ['breakout']}, 'reason': 'Too many false breakouts.'}))
        self.assertEqual((d.id, d.active, d.enforced, d.issued_at), (1, True, True, NOW))
        self.assertIn('breakout', d.summary)
        state = DirectiveState.model_validate(self.get(app, '/api/directives'))
        self.assertEqual([x.id for x in state.directives], [1])
        r = Directive.model_validate(self.post(app, '/api/directives/1/revoke', status=200))
        self.assertFalse(r.active)
        self.post(app, '/api/directives/9/revoke', status=404)
        self.post(app, '/api/directives', {'type': 'solvency', 'params': {}, 'reason': 'x'}, status=422)
        self.post(app, '/api/directives', {'type': 'astrology', 'params': {}, 'reason': 'x'}, status=422)

    def test_a_directive_issued_now_changes_no_past_result(self):
        app = self.app()
        paths = ['/api/fund', '/api/floors/directional', '/api/floors/market_neutral',
                 '/api/traders/directional-top1', '/api/strategies']
        before = {p: self.get(app, p) for p in paths}
        for body in ({'type': 'family_ban', 'params': {'families': ['trend', 'velez_gate', 'carry']}},
                     {'type': 'max_drawdown', 'params': {'limit': 0.001}},
                     {'type': 'solvency', 'params': {'reserve_months': 60}}):
            self.post(app, '/api/directives', dict(body, reason='From now on.'))
        self.assertEqual({p: self.get(app, p) for p in paths}, before)

    def test_tightened_limits_reach_the_floor_risk_manager(self):
        app = self.app()
        self.post(app, '/api/directives', {'type': 'max_gross_leverage', 'params': {'limit': 1.5},
                                           'reason': 'Less leverage.'})
        self.post(app, '/api/directives', {'type': 'max_drawdown', 'params': {'limit': 0.05}, 'reason': 'Tighter.'})
        lim = self.get(app, '/api/floor')['limits']
        self.assertEqual((lim['max_gross_leverage'], lim['max_trial_drawdown'], lim['max_floor_drawdown']),
                         (1.5, 0.05, 0.05))

    def test_cost_budget_breach_warns_and_is_recorded_with_an_alert_event(self):
        app = self.app()
        ceo = app.state.ctx.ceo
        self.post(app, '/api/directives', {'type': 'cost_budget', 'params': {'monthly_usd': 10},
                                           'reason': 'Keep the assistant cheap.'})
        self.assertTrue(ceo.within_budget())
        ceo.charge('tokens', 12.5, 'assistant')
        self.assertFalse(ceo.within_budget())
        h = Headline.model_validate(self.get(app, '/api/headline'))
        d = next(i for i in h.indicators if i.key == 'directives')
        self.assertEqual((d.status, d.value), ('warn', 1))
        state = DirectiveState.model_validate(self.get(app, '/api/directives'))
        self.assertEqual(len(state.breaches), 1)
        self.assertIsNone(state.breaches[0].cleared_at)
        self.assertIn('directives', [a.indicator for a in h.alerts])
        evs = [Event.model_validate(e) for e in self.get(app, '/api/events?limit=20')]
        self.assertIn('alert_raised', [e.kind for e in evs])
        self.assertIn('directive_breach', [e.kind for e in evs])
        # Revoked: the breach clears, and so does the alert.
        self.post(app, '/api/directives/1/revoke', status=200)
        h = Headline.model_validate(self.get(app, '/api/headline'))
        self.assertEqual(next(i for i in h.indicators if i.key == 'directives').status, 'ok')
        self.assertEqual(h.alerts, [])
        state = DirectiveState.model_validate(self.get(app, '/api/directives'))
        self.assertIsNotNone(state.breaches[0].cleared_at)

    def test_solvency_breach_is_critical_on_the_headline_at_once(self):
        app = self.app(costs=config.CostSettings(salary_monthly=10000.0))
        self.post(app, '/api/directives', {'type': 'solvency', 'params': {'reserve_months': 3},
                                           'reason': 'The fund must always remain solvent.'})
        h = Headline.model_validate(self.get(app, '/api/headline'))
        d = next(i for i in h.indicators if i.key == 'directives')
        self.assertEqual(d.status, 'critical')
        crit = [a for a in h.alerts if a.level == 'critical']
        self.assertTrue(crit)
        self.assertEqual(h.alerts[0].level, 'critical')   # critical first
        t = Treasury.model_validate(self.get(app, '/api/treasury'))
        self.assertAlmostEqual(t.reserve_required, 30000.0)
        self.assertEqual(t.reserve_months, 3.0)
        alerts = [Alert.model_validate(a) for a in self.get(app, '/api/alerts?open_only=true')]
        self.assertTrue(any(a.level == 'critical' for a in alerts))


if __name__ == '__main__':
    unittest.main()
