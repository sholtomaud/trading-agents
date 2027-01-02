"""Training once on recorded history (sims/training.py) and the funds that use it (engine.trade). Mechanics only."""
import dataclasses
import datetime as dt
import unittest

import numpy as np

from tests import sim_fixtures
from tests.sim_fixtures import plan
from trading_agents import config
from trading_agents.sims import engine, training
from trading_agents.sims.market import History, day_ms

START = dt.date(2027, 1, 1)


def history(days=260):
    return sim_fixtures.history(days=days, seed=8)      # its test window falls, so a strategy can beat holding


def settings(**lab):
    easy = dict(min_validation_sharpe=0.5, min_validation_trades=0, gate_min_sharpe=-50.0, gate_min_trades=0, room_families=(('trend', 'breakout'), ('carry',)), rooms=2)
    fund = dataclasses.replace(config.FundSettings(), gate_min_sharpe_lo=-50.0, min_validation_sharpe_lo=-50.0)
    return config.Settings(lab=dataclasses.replace(config.LabSettings(), **dict(easy, **lab)), fund=fund,
                           costs=config.CostSettings(hosting_monthly=304.375))


class Split(unittest.TestCase):
    def test_the_held_out_days_are_the_newest_and_come_after_the_test_window(self):
        h = history()
        w = training.windows(h)
        self.assertTrue(h.first < w.train < w.validation < w.test < w.end <= h.last)
        self.assertEqual(w.held[1], h.days)
        self.assertEqual(h.first + dt.timedelta(days=w.held[0]), w.end)

    def test_too_few_days_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'too few to train on'):
            training.windows(history(days=120))

    def test_the_agents_prices_end_where_the_held_out_days_begin(self):
        h = history()
        w = training.windows(h)
        r = training.Recorded(h, w.end)
        for interval in ('1h', '4h', '1d'):
            self.assertLess(r.bars('BTCUSDT', interval, 'spot', h.first, h.last).data[-1, 0], day_ms(w.end))
        self.assertLess(r.funding('BTCUSDT', h.first, h.last).data[-1, 0], day_ms(w.end))

    def test_a_world_told_which_days_to_trade_uses_only_those(self):
        h = history()
        w = training.windows(h)
        for seed in range(10):
            x = engine.World(h, plan(), seed, START, w.held)
            self.assertGreaterEqual(x.source[x.pre:].min(), w.held[0])
            self.assertLess(x.source[:x.pre].max(), w.held[0])


class Train(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.said = []
        cls.out = training.train(history(), settings(), 0, 1, 4, 3, 7, 1, lambda **kw: cls.said.append(kw))

    def test_changing_the_held_out_days_changes_nothing_the_agents_learned(self):
        h = history()
        cut = training.windows(h).held[0] * 24
        bars = {k: np.r_[a[:cut], a[cut:] * np.r_[1.0, [3.0] * 4, 1.0, 1.0]] for k, a in h.bars.items()}
        other = training.train(History(h.symbols, h.first, bars, h.funding), settings(), 0, 1, 4, 3, 7)
        self.assertEqual(other, self.out)

    def test_every_agent_is_accounted_for(self):
        xs = self.out['agents']
        self.assertGreaterEqual(len(xs), 4)
        self.assertEqual(sum(a['tried'] for a in xs), self.out['tried'])
        self.assertEqual(sum(a['outcome'] == 'passed' for a in xs), self.out['passed'])
        self.assertEqual(len(self.out['pool']), self.out['passed'])
        self.assertTrue(all(a['why'] for a in xs if a['outcome'] == 'failed'))

    def test_agents_of_different_groups_have_different_names(self):
        self.assertTrue(all(a['id'].startswith('r1-10') for a in self.out['agents']))

    def test_progress_is_told_every_generation(self):
        self.assertEqual([x['generation'] for x in self.said], [1, 2, 3])
        self.assertEqual(self.said[-1]['tried'], self.out['tried'])

    def test_the_live_gate_decides_who_joins(self):
        strict = training.train(history(), settings(gate_min_sharpe=50.0), 0, 1, 4, 3, 7)
        self.assertEqual((strict['pool'], strict['passed']), ([], 0))

    def test_the_best_that_failed_can_be_let_in_when_asked(self):
        strict = dict(training.train(history(), settings(gate_min_sharpe=50.0), 0, 1, 4, 3, 7), room=0)
        self.assertEqual(training.best_of([strict], False), [])
        let_in = training.best_of([strict, dict(strict, room=0, runners_up=[])], True)
        self.assertTrue(0 < len(let_in) <= training.RUNNERS_UP)
        self.assertEqual({x['passed'] for x in let_in}, {False})
        self.assertEqual([x['score'] for x in let_in], sorted((x['score'] for x in let_in), reverse=True))

    def test_rooms_split_into_groups_that_add_up(self):
        gs = training.groups(settings(), 100)
        self.assertEqual([sum(g['agents'] for g in gs if g['room'] == r) for r in (0, 1)], [100, 100])
        self.assertEqual([g['room'] for g in gs[:2]], [0, 1])


class Trade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pool = training.train(history(), settings(), 0, 1, 4, 3, 7)['pool']
        cls.held = training.windows(history()).held

    def fund(self, seed=1, pool=None, **kw):
        return engine.trade(history(), plan(**kw), settings(), seed, START, self.pool if pool is None else pool, self.held)

    def test_trained_strategies_trade_from_the_first_day_and_nothing_trains(self):
        self.assertTrue(self.pool)
        out = self.fund()
        self.assertEqual({s['id'] for s in out['replay']['strategies']}, {engine.SEED} | {p['id'] for p in self.pool})
        self.assertEqual({s['joined'] for s in out['replay']['strategies']}, {0})
        self.assertEqual((out['replay']['agents'], out['summary']['trials']), ([], 0))

    def test_what_strategies_made_adds_up_to_what_the_fund_made(self):
        r = self.fund()
        made = sum(s['made'] for s in r['replay']['strategies']) + r['replay']['other_made']
        self.assertAlmostEqual(made, r['summary']['trading'], delta=0.1)

    def test_the_same_seed_gives_the_same_fund(self):
        a, b, c = self.fund(3), self.fund(3), self.fund(4)
        self.assertEqual(a['replay'], b['replay'])
        self.assertNotEqual(a['replay']['btc'], c['replay']['btc'])

    def test_a_fund_with_no_trained_strategies_still_pays_its_costs(self):
        out = self.fund(pool=[])
        self.assertAlmostEqual(out['summary']['costs'], 40 * 10.0, delta=0.1)


if __name__ == '__main__':
    unittest.main()
