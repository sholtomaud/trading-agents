"""Pay in a study (sims/studies.py, sims/pay.py): what is kept of each fund, the goal, and the API."""
import dataclasses
import unittest

from fastapi.testclient import TestClient

from tests import test_sims_studies as base
from tests.helpers import stub_app
from trading_agents.sims import studies


class StudyPay(unittest.TestCase):
    setUp, make, until, run_one = base.Service.setUp, base.Service.make, base.Service.until, base.Service.run_one

    def test_what_trading_made_is_kept_to_the_last_day_even_when_costs_closed_the_fund(self):
        self.settings = dataclasses.replace(self.settings, costs=dataclasses.replace(self.settings.costs, salary_monthly=60_000))
        s = self.run_one(funds=2)
        self.assertEqual(s['outcome']['survived'], 0)
        t, rows = self.sims.studies.store.trading(s['id']), self.sims.studies.store.funds(s['id'])[1]
        self.assertEqual(t.shape, (2, 31))
        closed = int(rows[0][studies.HEAD.index('days')])
        self.assertAlmostEqual(t[0][closed] - t[0][0], rows[0][studies.HEAD.index('trading')], delta=0.05)
        self.assertGreater(len(set(t[0][closed:])), 1)

    def test_pay_for_the_goal_in_the_settings_or_another(self):
        s = self.run_one(funds=3)
        a = self.sims.studies.pay(s['id'])
        self.assertEqual((a['goal'], a['funds'], a['currency'], a['rows'][0]['invested']), (100_000, 3, 'AUD', 20_000))
        self.assertAlmostEqual(a['running_monthly'], self.settings.costs.hosting_monthly, places=1)       # the salary in the settings is not in it
        self.assertEqual(self.sims.studies.pay(s['id'], 40_000)['steps'][-1]['after_tax'], 40_000)
        self.assertIsNone(self.sims.studies.pay(99))

    def test_a_study_from_before_trading_was_kept_says_so(self):
        s = self.run_one(funds=2)
        self.sims.studies.store._do('ALTER TABLE funds DROP COLUMN trading')
        self.sims.close()
        self.sims = self.make()
        self.assertEqual((self.sims.studies.pay(s['id'])['funds'], self.sims.studies.study(s['id'])['finished']), (0, 2))

    def test_over_the_api(self):
        sid = self.run_one(funds=2)['id']
        app = stub_app()
        app.state.ctx.sims = self.sims
        with TestClient(app) as c:
            self.assertEqual(c.get(f'/api/studies/{sid}/pay').json()['goal'], 100_000)
            self.assertEqual(c.get(f'/api/studies/{sid}/pay?goal=50000').json()['goal'], 50_000)
            self.assertEqual(c.get(f'/api/studies/{sid}/pay?goal=0').status_code, 422)
            self.assertEqual(c.get('/api/studies/99/pay').status_code, 404)


if __name__ == '__main__':
    unittest.main()
