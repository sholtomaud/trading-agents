"""GET /api/settings and POST /api/settings/{group}: the owner's settings as forms instead of the .ini (issue #40).

A saved cost or risk limit counts from the day it is saved and never rewrites earlier days; the .ini
stays the starting point, and everything saved survives a restart.
"""
import datetime as dt
import math
import os
import shutil
import tempfile
import types
import unittest

from fastapi.testclient import TestClient

from trading_agents import config
from trading_agents.__main__ import build
from trading_agents.app import create_app
from trading_agents.ceo import directives as D
from trading_agents.ceo import treasury as TR
from trading_agents.lab import work
from trading_agents.models import Event, Headline, RunwayHistory, SettingGroup, SettingsState, Treasury
from trading_agents.settings_form import GROUPS, apply
from trading_agents.source import RunDirSource

from tests.helpers import GOLDEN

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 13, 10, 0, tzinfo=UTC)       # the golden fund's last day is 2026-12-15
FAST = config.CeoSettings(paths=300)
COSTS = {'hosting_monthly': 304.375, 'salary_monthly': 3043.75, 'other_monthly': 0, 'compute_monthly': 0,
         'tokens_monthly_budget': 0, 'tax_provision_rate': 0}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ta-settings-')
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

    def get(self, app, path):
        r = TestClient(app).get(path)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def save(self, app, group, values, status=200):
        r = TestClient(app).post(f'/api/settings/{group}', json={'values': values})
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def group(self, app, key):
        return next(g for g in SettingsState.model_validate(self.get(app, '/api/settings')).groups if g.key == key)

    def values(self, app, key):
        return {f.key: f.value for f in self.group(app, key).fields}


class Form(Base):
    def test_the_groups_with_current_and_suggested_values(self):
        app = self.app()
        groups = SettingsState.model_validate(self.get(app, '/api/settings')).groups
        self.assertEqual([g.key for g in groups], ['costs', 'risk', 'alerts', 'assistant', 'lab'])
        for g in groups:
            self.assertIsNone(g.saved_at)
            self.assertFalse(g.needs_restart)
            for f in g.fields:
                self.assertTrue(f.label and f.help, f.key)
                self.assertIsNotNone(f.suggested, f.key)
        self.assertEqual(self.values(app, 'risk'),
                         {'max_gross_leverage': 3.0, 'max_trial_drawdown': 20.0, 'max_floor_drawdown': 10.0})
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'ceo.sqlite3')))   # looking writes nothing

    def test_every_groups_suggested_values_can_be_saved(self):
        app = self.app()
        for g in SettingsState.model_validate(self.get(app, '/api/settings')).groups:
            want = {f.key: f.suggested for f in g.fields}
            saved = SettingGroup.model_validate(self.save(app, g.key, want))
            self.assertEqual({f.key: f.value for f in saved.fields}, want)
            self.assertEqual(saved.saved_at, NOW)

    def test_suggested_costs_are_only_a_suggestion_until_saved(self):
        app = self.app()
        g = self.group(app, 'costs')
        self.assertGreater(sum(f.suggested for f in g.fields if f.kind == 'money'), 0)
        self.assertEqual(sum(f.value for f in g.fields if f.kind == 'money'), 0)
        self.assertEqual(Treasury.model_validate(self.get(app, '/api/treasury')).costs_monthly, 0)

    def test_what_is_refused_says_why_and_saves_nothing(self):
        app = self.app()
        for group, values, words in (
                ('costs', {'hosting_monthly': -1}, 'Hosting'),
                ('costs', {'hosting_monthly': 'lots'}, 'Hosting'),
                ('costs', {'hosting_monthly': True}, 'Hosting'),
                ('costs', {'hosting_monthly': None}, 'Hosting'),
                ('costs', {'tax_provision_rate': 100}, 'Tax'),
                ('costs', {'host': 1}, 'host'),
                ('costs', {}, 'Nothing'),
                ('risk', {'max_trial_drawdown': 0}, 'drawdown'),
                ('risk', {'max_gross_leverage': 0}, 'leverage'),
                ('alerts', {'p_close_12m_warn': 60, 'p_close_12m_critical': 50}, 'critical'),
                ('alerts', {'drawdown_warn': 90, 'drawdown_critical': 80}, 'critical'),
                ('alerts', {'runway_warn_months': 2, 'runway_critical_months': 3}, 'critical'),
                ('alerts', {'benchmark_days': 10.5}, 'whole'),
                ('assistant', {'effort': 'extreme'}, 'effort'),
                ('assistant', {'model': 'rm -rf /'}, 'Model'),
                ('assistant', {'enabled': 'yes'}, 'on'),
                ('lab', {'quiet_from': '22:00', 'quiet_until': ''}, 'both'),
                ('lab', {'quiet_from': '25:00', 'quiet_until': '07:00'}, 'Quiet')):
            with self.subTest(group=group, values=values):
                self.assertIn(words.lower(), self.save(app, group, values, 422)['detail'].lower())
        for g in SettingsState.model_validate(self.get(app, '/api/settings')).groups:
            self.assertIsNone(g.saved_at, g.key)
        self.assertEqual(TestClient(app).post('/api/settings/server', json={'values': {'port': 1}}).status_code, 404)

    def test_a_number_that_is_not_finite_is_refused(self):
        for bad in (math.nan, math.inf):
            with self.assertRaises(ValueError):
                apply(config.Settings(), 'costs', {'hosting_monthly': bad})

    def test_saving_logs_what_changed(self):
        app = self.app()
        self.save(app, 'costs', COSTS)
        e = [Event.model_validate(x) for x in self.get(app, '/api/events')]
        e = [x for x in e if x.kind == 'settings_changed']
        self.assertEqual(len(e), 1)
        self.assertIn('Hosting $0 to $304.38', e[0].message)
        self.assertNotIn('Other', e[0].message)      # unchanged
        self.save(app, 'costs', COSTS)               # nothing changed: nothing logged
        self.assertEqual(sum(x['kind'] == 'settings_changed' for x in self.get(app, '/api/events')), 1)

    def test_a_restart_keeps_what_was_saved_over_the_ini(self):
        app = self.app()
        self.save(app, 'costs', COSTS)
        self.save(app, 'risk', {'max_gross_leverage': 2, 'max_trial_drawdown': 15, 'max_floor_drawdown': 7})
        app.state.ctx.ceo.close()
        again = self.app(costs=config.CostSettings(hosting_monthly=1.0))
        self.assertEqual(self.values(again, 'costs')['hosting_monthly'], 304.375)
        self.assertEqual(again.state.ctx.settings.max_gross_leverage, 2.0)
        self.assertEqual(again.state.ctx.settings.max_trial_drawdown, 0.15)

    def test_a_saved_row_this_version_cannot_read_is_skipped(self):
        app = self.app()
        self.save(app, 'risk', {'max_gross_leverage': 2})
        app.state.ctx.ceo.store.execute("INSERT INTO settings (saved_at, grp, doc) VALUES (?, 'risk', ?)",
                                        (NOW.isoformat(), '{"max_gross_leverage": -4}'))
        app.state.ctx.ceo.close()
        self.assertEqual(self.app().state.ctx.settings.max_gross_leverage, 2.0)


class Costs(Base):
    def test_costs_count_from_the_day_they_are_saved(self):
        app = self.app()
        before = {p.date: p for p in Treasury.model_validate(self.get(app, '/api/treasury')).cash_flow}
        self.save(app, 'costs', COSTS)
        t = Treasury.model_validate(self.get(app, '/api/treasury'))
        today = NOW.date()
        for p in t.cash_flow:
            if p.date < today:
                self.assertEqual(p, before[p.date])
            else:
                self.assertAlmostEqual(p.costs, 110.0, places=4)
        self.assertEqual(sum(p.date >= today for p in t.cash_flow), 3)    # 13, 14 and 15 December
        self.assertAlmostEqual(t.costs_30d, 330.0, places=2)
        self.assertAlmostEqual(t.costs_monthly, 304.375 + 3043.75)
        self.assertEqual({c.kind: c.last_30d for c in t.costs}['hosting'], 30.0)
        self.assertNotIn('[costs]', t.paper_note)

    def test_a_second_change_leaves_the_days_under_the_first_alone(self):
        app = self.app()
        self.save(app, 'costs', COSTS)
        self.now = NOW + dt.timedelta(days=2)
        self.save(app, 'costs', {**COSTS, 'salary_monthly': 0})
        t = Treasury.model_validate(self.get(app, '/api/treasury'))
        self.assertEqual([round(p.costs, 4) for p in t.cash_flow[-3:]], [110.0, 110.0, 10.0])

    def test_the_headline_and_a_new_forecast_follow_at_once(self):
        app = self.app()
        h = {i.key: i for i in Headline.model_validate(self.get(app, '/api/headline')).indicators}
        self.assertEqual(h['runway'].value_text, 'Costs not set')
        self.save(app, 'costs', COSTS)
        h = {i.key: i for i in Headline.model_validate(self.get(app, '/api/headline')).indicators}
        self.assertNotEqual(h['runway'].status, 'unknown')
        self.assertIsNotNone(h['runway'].value)          # $20,000 at $3,348 a month runs out
        r = RunwayHistory.model_validate(self.get(app, '/api/runway'))
        self.assertLess(r.latest.median_months, 12)

    def test_costs_in_the_ini_still_count_from_the_start(self):
        eq = [(dt.date(2026, 12, 1) + dt.timedelta(days=i), 100.0) for i in range(4)]
        c = config.CostSettings(hosting_monthly=30.4375)
        a = TR.build(eq, capital=100.0, costs=c, charges=[], reserve_months=6.0)
        b = TR.build(eq, capital=100.0, costs=c, charges=[], reserve_months=6.0, schedule=[(dt.date.min, c)])
        self.assertEqual([round(p['costs'], 6) for p in a.points], [1.0, 1.0, 1.0])
        self.assertEqual(a.points, b.points)


class Limits(Base):
    def test_a_risk_limit_counts_from_the_day_it_is_saved(self):
        app = self.app()
        self.save(app, 'risk', {'max_trial_drawdown': 5, 'max_floor_drawdown': 4, 'max_gross_leverage': 1.5})
        p = app.state.ctx.ceo.policy()
        day, before = NOW.date(), NOW.date() - dt.timedelta(days=1)
        self.assertTrue(p)       # the book must read the policy although no directive is in force
        for name, old, new in (('max_trial_drawdown', 0.2, 0.05), ('max_floor_drawdown', 0.1, 0.04),
                               ('max_gross_leverage', 3.0, 1.5)):
            self.assertEqual((p.setting(name, before, new), p.setting(name, day, new)), (old, new), name)
        self.assertEqual(app.state.ctx.floor.limits.max_gross_leverage, 1.5)

    def test_without_saved_settings_a_policy_uses_what_it_is_given(self):
        p = D.Policy([])
        self.assertFalse(p)
        self.assertEqual(p.setting('max_trial_drawdown', NOW.date(), 0.33), 0.33)

    def test_a_directive_still_only_tightens_a_saved_limit(self):
        app = self.app()
        self.save(app, 'risk', {'max_floor_drawdown': 8})
        r = TestClient(app).post('/api/directives', json={'type': 'max_drawdown', 'params': {'limit': 0.05},
                                                          'reason': 'careful'})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(app.state.ctx.floor.limits.max_floor_drawdown, 0.05)

    def test_fixed_costs_in_the_solvency_rule_follow_the_dates(self):
        d = dt.date(2026, 12, 1)
        p = D.Policy([], steps=[(dt.date.min, {'fixed_daily': 1.0, 'monthly_costs': 30.0}),
                                (dt.date(2026, 12, 4), {'fixed_daily': 10.0, 'monthly_costs': 300.0})])
        self.assertEqual([p.costs_through(d, d + dt.timedelta(days=i)) for i in range(6)], [0, 1, 2, 12, 22, 32])
        self.assertEqual((p.monthly_at(dt.date(2026, 12, 3)), p.monthly_at(dt.date(2026, 12, 4))), (30.0, 300.0))
        flat = D.Policy([], fixed_daily=2.0, monthly_costs=60.0)
        self.assertEqual((flat.costs_through(d, d + dt.timedelta(days=5)), flat.monthly_at(d)), (10.0, 60.0))

    def test_saving_a_limit_does_not_change_the_books_past(self):
        app = self.app()
        def past(b):
            return {k: [x for x in fl.equity if x[0] < NOW.date()] for k, fl in b.floors.items()}
        before = past(app.state.ctx.fund.book())
        self.save(app, 'risk', {'max_trial_drawdown': 1, 'max_floor_drawdown': 1})
        self.assertEqual(past(app.state.ctx.fund.book()), before)


class Applies(Base):
    def test_alert_thresholds(self):
        app = self.app()
        self.save(app, 'alerts', {'default_reserve_months': 9})
        self.assertEqual(Treasury.model_validate(self.get(app, '/api/treasury')).reserve_months, 9.0)

    def test_the_assistant_turns_on_without_a_restart(self):
        app = self.app()
        app.state.ctx.assistant.client_factory = lambda: types.SimpleNamespace()
        self.assertFalse(self.get(app, '/api/assistant')['enabled'])
        self.save(app, 'assistant', {'enabled': True, 'model': 'claude-haiku-5-5'})
        a = self.get(app, '/api/assistant')
        self.assertEqual((a['enabled'], a['model']), (True, 'claude-haiku-5-5'))

    def test_the_labs_worker_limits_reach_the_running_pool(self):
        app = self.app()
        app.state.ctx.pool = types.SimpleNamespace(settings=app.state.ctx.settings.compute)
        self.save(app, 'lab', {'max_workers': 2, 'quiet_from': '22:00', 'quiet_until': '07:30'})
        c = app.state.ctx.pool.settings
        self.assertEqual((c.max_workers, c.quiet_hours), (2, (dt.time(22), dt.time(7, 30))))
        v = self.values(app, 'lab')
        self.assertEqual((v['quiet_from'], v['quiet_until']), ('22:00', '07:30'))
        self.save(app, 'lab', {'quiet_from': '', 'quiet_until': ''})
        self.assertIsNone(app.state.ctx.pool.settings.quiet_hours)

    def test_turning_the_lab_on_waits_for_a_restart_and_then_runs(self):
        s = config.Settings(data_dir=self.dir, runs_dir=GOLDEN, ceo=FAST, market='fixtures')
        app = build(s)
        g = SettingGroup.model_validate(self.save(app, 'lab', {'enabled': True}))
        self.assertTrue(g.needs_restart)
        self.assertIsNone(app.state.ctx.lab)
        app.state.ctx.ceo.close()
        again = build(s)
        self.assertIsNotNone(again.state.ctx.lab)
        self.assertIsNotNone(again.state.ctx.pool)
        self.assertFalse(self.group(again, 'lab').needs_restart)

    def test_no_group_offers_a_machine_setting_or_a_secret(self):
        keys = {f.key for g in GROUPS for f in g.fields}
        for k in ('host', 'port', 'static_dir', 'dir', 'runs_dir', 'db', 'mode', 'market', 'api_key'):
            self.assertNotIn(k, keys)


if __name__ == '__main__':
    unittest.main()
