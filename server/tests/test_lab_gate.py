"""Work package 12: the graduation gate, freezing, and the test window scored once."""
import datetime as dt
import tempfile
import unittest

from tests.lab_stub import Stub, registered
from tests.test_lab_rooms import Clock
from trading_agents import config
from trading_agents.lab.gate import judge
from trading_agents.lab.ledger import TestWindowUsed
from trading_agents.lab.rooms import Lab


class Judge(unittest.TestCase):
    def test_all_three_rules(self):
        ok, reasons = judge(dict(sharpe=1.4, trades=31, total_return=0.12, buy_and_hold_return=0.05))
        self.assertTrue(ok)
        self.assertEqual([r['rule'] for r in reasons], ['sharpe', 'trades', 'buy_and_hold'])
        self.assertEqual([r['text'] for r in reasons],
                         ['Test Sharpe 1.40 ≥ 1.00', '31 test trades ≥ 30', 'Return +12.00% beats buy-and-hold +5.00%'])

    def test_each_rule_can_fail(self):
        for m, rule in ((dict(sharpe=0.99, trades=40, total_return=0.2, buy_and_hold_return=0.0), 'sharpe'),
                        (dict(sharpe=2.0, trades=29, total_return=0.2, buy_and_hold_return=0.0), 'trades'),
                        (dict(sharpe=2.0, trades=40, total_return=0.1, buy_and_hold_return=0.1), 'buy_and_hold'),
                        (dict(sharpe=None, trades=40, total_return=0.2, buy_and_hold_return=0.0), 'sharpe')):
            ok, reasons = judge(m)
            self.assertFalse(ok)
            self.assertEqual([r['rule'] for r in reasons if not r['passed']], [rule])
        self.assertIn('Test Sharpe 0.99 < 1.00', judge(dict(sharpe=0.99))[1][0]['text'])
        # Negative numbers carry a real minus sign, as everywhere in the UI.
        reasons = judge(dict(sharpe=-4.4, trades=40, total_return=-0.26, buy_and_hold_return=-0.29))[1]
        self.assertEqual(reasons[0]['text'], 'Test Sharpe −4.40 < 1.00')
        self.assertEqual(reasons[2]['text'], 'Return −26.00% beats buy-and-hold −29.00%')


class GateInTheRooms(unittest.TestCase):
    def setUp(self):
        self.reg = registered()
        self.reg.__enter__()
        self.tmp = tempfile.TemporaryDirectory()
        s = config.Settings(data_dir=self.tmp.name, market='fixtures', lab=config.LabSettings(
            enabled=True, rooms=1, agents_per_room=12, seed=5, room_families=(('stub',),), symbols=('BTCUSDT',),
            train_start=dt.date(2026, 4, 1), validation_start=dt.date(2026, 8, 1), test_start=dt.date(2026, 10, 1),
            test_end=dt.date(2026, 12, 1), children=2, generation_seconds=0, min_validation_sharpe=-100.0,
            min_validation_trades=0))
        self.lab = Lab(s, clock=Clock())
        self.lab.setup()
        self.lab.run_inline(3)

    def tearDown(self):
        self.lab.close()
        self.reg.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_verdicts_follow_the_rules_and_both_outcomes_are_kept(self):
        verdicts = self.lab.gate.results()
        self.assertTrue(any(v['passed'] for v in verdicts))
        self.assertTrue(any(not v['passed'] for v in verdicts))
        for v in verdicts:
            self.assertEqual(v['passed'], judge(v['metrics'])[0])
            self.assertEqual(v['window'], {'kind': 'test', 'start': '2026-10-01', 'end': '2026-12-01'})
            self.assertGreater(v['n_trials'], 0)
            self.assertIsNotNone(v['deflated_sharpe'])
        self.assertEqual(self.lab.ledger.count_tests(), len(verdicts))

    def test_graduates_are_frozen_with_code_hash_and_cutoff(self):
        grads = self.lab.gate.graduates()
        self.assertTrue(grads)
        for g in grads:
            a = self.lab.store.get(g['agent_id'])
            self.assertEqual(a.state, 'graduated')
            trial = self.lab.ledger.get(g['trial_id'])
            self.assertEqual(trial.window.kind, 'validation')
            self.assertEqual((g['params'], g['family'], g['code_hash']), (trial.params, 'stub', Stub().code_hash()))
            self.assertEqual(g['data_cutoff'], '2026-12-01')
            self.assertEqual(g['floor'], 'directional')
            self.assertEqual(set(g['windows']), {'train', 'validation', 'test'})
            self.assertIsNotNone(g['deflated_sharpe'])
        # Graduates were replaced: the room keeps its size.
        active = [a for a in self.lab.store.agents() if a.state in ('idle', 'searching', 'evaluating')]
        self.assertEqual(len(active), 12)

    def test_a_failed_candidate_cannot_graduate_or_be_scored_again(self):
        failed = [v for v in self.lab.gate.results() if not v['passed']]
        for v in failed:
            agent_id = self.lab.ledger.get(v['trial_id']).agent_id
            g = self.lab.gate.graduate(agent_id)       # the agent may graduate later, with another candidate
            if g is not None:
                self.assertNotEqual(g['trial_id'], v['trial_id'])
            with self.assertRaises(TestWindowUsed):
                self.lab.ledger.record_test(v['trial_id'], v['metrics'])
        ids = [v['trial_id'] for v in self.lab.gate.results()]
        self.assertEqual(len(ids), len(set(ids)))

    def test_the_api_views(self):
        d = self.lab.agent_detail(self.lab.gate.graduates()[0]['agent_id'])
        self.assertEqual(d['state'], 'graduated')
        self.assertTrue(d['gate'][0]['passed'])
        self.assertEqual(d['graduate']['data_cutoff'], '2026-12-01')
        self.assertTrue(d['test']['passed'])
        self.assertEqual(len(self.lab.graduates()), len(self.lab.gate.graduates()))


if __name__ == '__main__':
    unittest.main()
