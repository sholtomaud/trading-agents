"""One simulation (sims/engine.py): the lab, the floors, the traders and the treasury over a made-up market.
Mechanics only: no number here says anything about a strategy."""
import dataclasses
import datetime as dt
import json
import unittest

from tests.sim_fixtures import history, plan
from trading_agents import config
from trading_agents.sims import engine

START = dt.date(2027, 1, 1)


def settings(costs=None, **lab):
    base = dict(room_families=(('trend', 'mean_reversion'), ('breakout',)), rooms=2, min_validation_sharpe=0.5,
                min_validation_trades=0, gate_min_trades=0, minute_rooms=1)
    base.update(lab)
    return config.Settings(lab=config.LabSettings(**base), costs=costs or config.CostSettings())


def run(seed=0, costs=None, p=None, **lab):
    return engine.simulate(history(), p or plan(), settings(costs, **lab), seed, START)


class OneRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seen = []
        cls.out = engine.simulate(history(), plan(), settings(config.CostSettings(hosting_monthly=304.375)), 4, START,
                                  progress=lambda **kw: cls.seen.append(kw))
        cls.s, cls.r = cls.out['summary'], cls.out['replay']

    def test_every_day_is_there_and_it_is_json(self):
        r = json.loads(json.dumps(self.out))['replay']
        self.assertEqual(r['start'], '2027-01-01')
        self.assertEqual(r['days'], 40)
        for k in ('nav', 'costs', 'btc', 'trials', 'graduates'):
            self.assertEqual(len(r[k]), 41, k)
        for f in r['floors']:
            self.assertEqual(len(f['equity']), 41)
        self.assertEqual(len(r['btc_hours']), 40 * 24)

    def test_the_fund_starts_with_its_capital_and_pays_its_costs_daily(self):
        self.assertEqual(self.r['nav'][0], 20000)
        self.assertAlmostEqual(self.r['costs'][1], 10.0, places=2)
        self.assertAlmostEqual(self.r['costs'][-1], 400.0, places=1)
        for d in (1, 20, 40):
            trading = sum(f['equity'][d] for f in self.r['floors'])
            self.assertAlmostEqual(self.r['nav'][d], trading - self.r['costs'][d], places=1)

    def test_what_strategies_made_adds_up_to_what_the_floors_made(self):
        made = sum(x['made'] for x in self.r['strategies']) + self.r['other_made']
        trading = sum(f['equity'][-1] for f in self.r['floors']) - 20000
        self.assertAlmostEqual(made, trading, places=0)

    def test_agents_train_inside_the_run(self):
        agents = self.r['agents']
        self.assertGreaterEqual(len(agents), 4)
        self.assertTrue(all(0 <= g[0] <= 40 for a in agents for g in a['generations']))
        self.assertGreater(self.s['trials'], 0)
        self.assertEqual(self.r['trials'], sorted(self.r['trials']))

    def test_a_graduate_trades_only_from_the_day_after_it_was_found(self):
        lab = [x for x in self.r['strategies'] if x['source'] == 'lab']
        self.assertTrue(lab, 'this seed should graduate at least one agent')
        by = {a['id']: a for a in self.r['agents']}
        for x in lab:
            self.assertGreaterEqual(x['joined'], by[x['agent']]['born'])
            self.assertTrue(all(h[0] > x['joined'] for h in x['held']))

    def test_progress_is_reported(self):
        self.assertEqual(self.seen[-1]['day'], 40)
        self.assertGreater(self.seen[-1]['trials'], 0)

    def test_the_summary_says_how_it_ended(self):
        self.assertTrue(self.s['survived'])
        self.assertEqual(self.s['final'], self.r['nav'][-1])
        self.assertEqual(self.s['top_up'], 0)
        self.assertEqual(self.s['start_capital'], 20000)


class Whole(unittest.TestCase):
    def test_the_same_seed_gives_the_same_run(self):
        a, b, c = run(3), run(3), run(4)
        for x in (a, b, c):
            x['summary'].pop('seconds')
        self.assertEqual(a, b)
        self.assertNotEqual(a['replay']['nav'], c['replay']['nav'])

    def test_nothing_is_decided_with_knowledge_of_a_later_day(self):
        short, long = run(4)['replay'], run(4, p=plan(days=70))['replay']
        for k in ('nav', 'trials', 'graduates', 'btc'):
            self.assertEqual(long[k][:41], short[k], k)
        self.assertEqual([e for e in long['events'] if e[0] < 40], [e for e in short['events'] if e[0] < 40])

    def test_a_fund_that_cannot_pay_closes_and_says_what_would_have_kept_it_open(self):
        costs = config.CostSettings(salary_monthly=30.4375 * 600)      # 600 a day against 20,000
        out = run(1, costs)
        s, r = out['summary'], out['replay']
        self.assertFalse(s['survived'])
        closed = r['closed']
        level = 30.4375 * 600                                          # one month of costs
        self.assertLess(r['nav'][closed], level)
        self.assertGreaterEqual(r['nav'][closed - 1], level)
        self.assertEqual(s['closed_on'], (START + dt.timedelta(days=closed - 1)).isoformat())
        self.assertAlmostEqual(s['top_up'], level - min(r['nav_if_kept_open']), delta=1)
        self.assertEqual(s['final'], r['nav'][closed])
        self.assertEqual(r['nav'][closed:], [r['nav'][closed]] * (41 - closed))

    def test_the_ai_budget_is_a_cost_too(self):
        out = run(1, config.CostSettings(tokens_monthly_budget=304.375))
        self.assertAlmostEqual(out['replay']['costs'][-1], 400.0, places=1)

    def test_only_the_strategy_with_no_fitted_parameters_joins_from_the_start(self):
        seeds = [x['id'] for x in run(1)['replay']['strategies'] if x['source'] == 'seed']
        self.assertEqual(seeds, ['carry_btc_eth'])

    def test_it_leaves_no_files_and_no_live_settings_behind(self):
        s = settings()
        before = dataclasses.asdict(s)
        engine.simulate(history(), plan(days=30), s, 0, START)
        self.assertEqual(dataclasses.asdict(s), before)


if __name__ == '__main__':
    unittest.main()
