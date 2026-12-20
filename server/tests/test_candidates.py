"""Strategies at scale (issue #10): the leaderboard a page at a time, and every lab candidate browsable.

The lab scores thousands of configurations an hour. Each one is a candidate in the trial ledger,
with backtest scores only (train, validation and, for a few, the test window); only a candidate
that passes the gate becomes a strategy. These tests cover paging the strategies, listing the
candidates without ranking them as strategies, and one candidate's full configuration.
"""
import datetime as dt
import tempfile
import unittest

from fastapi.testclient import TestClient

from tests.lab_stub import registered
from tests.test_fund_api import Base
from tests.test_lab_rooms import Clock
from tests.test_lab_rooms_api import lab_settings
from trading_agents import __main__ as entry
from trading_agents.lab.ledger import TrialLedger
from trading_agents.lab.rooms import Lab
from trading_agents.lab.types import Trial, Window
from trading_agents.models import LabCandidateDetail, LabCandidatePage, Leaderboard

T0 = dt.datetime(2026, 12, 16, 9, 0, tzinfo=dt.timezone.utc)
TRAIN = Window('train', dt.date(2026, 4, 1), dt.date(2026, 8, 1))
VALID = Window('validation', dt.date(2026, 8, 1), dt.date(2026, 10, 1))


def trial(agent, params, window, sharpe, room='room-1', family='trend', minute=0):
    return Trial(agent_id=agent, room_id=room, family=family, params=params, symbols=('BTCUSDT',), window=window,
                 metrics=dict(sharpe=sharpe, sharpe_daily=sharpe / 19.1, trades=12, total_return=0.05, max_dd=0.1),
                 behaviour=(0.1, 0.2, 0.3, 0.4), code_hash='abc', created_at=T0 + dt.timedelta(minutes=minute))


class LedgerCandidates(unittest.TestCase):
    def setUp(self):
        self.l = TrialLedger(':memory:')
        # a: trained and validated; b: trained only; c: trained twice (same configuration), validated;
        # d: another room and family.
        self.a = self.l.append(trial('r1-0001', {'n': 1}, TRAIN, 1.5, minute=0))
        self.l.append(trial('r1-0001', {'n': 1}, VALID, 0.8, minute=1))
        self.b = self.l.append(trial('r1-0001', {'n': 2}, TRAIN, 2.5, minute=2))
        self.c = self.l.append(trial('r1-0002', {'n': 3}, TRAIN, 0.5, minute=3))
        self.l.append(trial('r1-0002', {'n': 3}, TRAIN, 0.5, minute=4))
        self.l.append(trial('r1-0002', {'n': 3}, VALID, 1.2, minute=5))
        self.d = self.l.append(trial('r2-0001', {'n': 4}, TRAIN, 0.9, room='room-2', family='carry', minute=6))
        self.l.record_test(self.c + 2, dict(sharpe=1.1, trades=31))

    def tearDown(self):
        self.l.close()

    def test_one_row_per_configuration_with_its_train_and_validation_scores(self):
        total, rows = self.l.candidates_page()
        self.assertEqual(total, 4)
        by_id = {r['id']: r for r in rows}
        self.assertEqual(set(by_id), {self.a, self.b, self.c, self.d})
        self.assertEqual((by_id[self.a]['train_sharpe'], by_id[self.a]['validation_sharpe']), (1.5, 0.8))
        self.assertEqual((by_id[self.b]['train_sharpe'], by_id[self.b]['validation_sharpe']), (2.5, None))
        self.assertEqual(by_id[self.c]['evaluations'], 3)
        self.assertTrue(by_id[self.c]['tested'])
        self.assertFalse(by_id[self.a]['tested'])

    def test_sorted_by_validation_first_unvalidated_last_then_paged(self):
        _, rows = self.l.candidates_page(sort='validation')
        self.assertEqual([r['id'] for r in rows], [self.c, self.a, self.b, self.d])
        _, rows = self.l.candidates_page(sort='train')
        self.assertEqual([r['id'] for r in rows][:2], [self.b, self.a])
        _, rows = self.l.candidates_page(sort='newest')
        self.assertEqual(rows[0]['id'], self.d)
        total, rows = self.l.candidates_page(sort='validation', limit=2, offset=2)
        self.assertEqual((total, [r['id'] for r in rows]), (4, [self.b, self.d]))

    def test_filters(self):
        self.assertEqual(self.l.candidates_page(room_id='room-2')[0], 1)
        self.assertEqual(self.l.candidates_page(family='trend')[0], 3)
        self.assertEqual(self.l.candidates_page(agent_id='r1-0002')[0], 1)
        self.assertEqual([r['id'] for r in self.l.candidates_page(tested=True)[1]], [self.c])
        self.assertEqual(self.l.candidates_page(validated=True)[0], 2)

    def test_every_evaluation_of_one_candidate(self):
        rows = self.l.evaluations(self.c)
        self.assertEqual([t.window.kind for t in rows], ['train', 'train', 'validation'])
        with self.assertRaises(KeyError):
            self.l.evaluations(999)


class CandidatesApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = registered()
        cls.reg.__enter__()
        cls.tmp = tempfile.TemporaryDirectory()
        lab = Lab(lab_settings(cls.tmp.name), clock=Clock())
        lab.setup()
        lab.run_inline(3)
        lab.close()
        cls.app = entry.build(lab_settings(cls.tmp.name))
        cls.client = TestClient(cls.app)

    @classmethod
    def tearDownClass(cls):
        cls.app.state.ctx.lab.close()
        cls.reg.__exit__(None, None, None)
        cls.tmp.cleanup()

    def test_a_page_of_candidates_labelled_as_backtest(self):
        r = self.client.get('/api/lab/candidates', params=dict(limit=5))
        self.assertEqual(r.status_code, 200, r.text)
        page = LabCandidatePage.model_validate(r.json())
        self.assertEqual((page.offset, page.limit, len(page.candidates)), (0, 5, 5))
        self.assertGreater(page.total, 5)
        self.assertGreaterEqual(page.evaluations, page.total)
        self.assertIn('never', page.note.lower())
        c = page.candidates[0]
        self.assertTrue(c.agent_id.startswith('r'))
        self.assertTrue(c.params_summary)
        nxt = LabCandidatePage.model_validate(self.client.get('/api/lab/candidates', params=dict(limit=5, offset=5)).json())
        self.assertFalse({x.id for x in page.candidates} & {x.id for x in nxt.candidates})

    def test_filters_and_sort(self):
        room2 = LabCandidatePage.model_validate(self.client.get('/api/lab/candidates', params=dict(room='room-2')).json())
        self.assertTrue(all(c.room_id == 'room-2' for c in room2.candidates))
        vals = [c.validation_sharpe for c in LabCandidatePage.model_validate(
            self.client.get('/api/lab/candidates', params=dict(sort='validation', validated='true', limit=50)).json()).candidates]
        self.assertTrue(vals)
        self.assertEqual(vals, sorted(vals, reverse=True))
        self.assertEqual(self.client.get('/api/lab/candidates', params=dict(sort='nope')).status_code, 422)

    def test_one_candidate_with_its_full_configuration_and_settings(self):
        first = LabCandidatePage.model_validate(self.client.get('/api/lab/candidates', params=dict(validated='true')).json()).candidates[0]
        r = self.client.get(f'/api/lab/candidates/{first.id}')
        self.assertEqual(r.status_code, 200, r.text)
        d = LabCandidateDetail.model_validate(r.json())
        self.assertEqual(d.id, first.id)
        self.assertIsInstance(d.params, dict)
        self.assertTrue(d.params)
        self.assertIsInstance(d.symbols, list)  # the stub method trades no symbols
        self.assertTrue(d.code_hash)
        self.assertTrue({e.window for e in d.history} >= {'train', 'validation'})
        self.assertEqual(d.evaluations, len(d.history))
        self.assertEqual(d.windows.test.start, dt.date(2026, 10, 1))
        self.assertEqual(d.gate_rules.min_trades, 30)
        self.assertGreater(d.room_trials, 0)
        self.assertEqual(self.client.get('/api/lab/candidates/999999').status_code, 404)

    def test_off_without_the_lab(self):
        app = entry.build(lab_settings(tempfile.mkdtemp(), enabled=False))
        c = TestClient(app)
        page = c.get('/api/lab/candidates').json()
        self.assertEqual((page['total'], page['candidates']), (0, []))
        self.assertEqual(c.get('/api/lab/candidates/1').status_code, 404)


class StrategiesPaged(Base):
    def test_a_page_at_a_time_with_the_total(self):
        app = self.app()
        lb = Leaderboard.model_validate(self.get(app, '/api/strategies?limit=2'))
        self.assertEqual((lb.total, lb.offset, lb.limit, len(lb.strategies)), (3, 0, 2, 2))
        rest = Leaderboard.model_validate(self.get(app, '/api/strategies?limit=2&offset=2'))
        self.assertEqual(len(rest.strategies), 1)
        self.assertFalse({s.id for s in lb.strategies} & {s.id for s in rest.strategies})
        self.assertEqual(Leaderboard.model_validate(self.get(app, '/api/strategies')).limit, 100)

    def test_ranked_and_unranked_apart(self):
        app = self.app()
        # The seeds have 13 forward days on the golden fixtures, one short of ranking.
        ranked = Leaderboard.model_validate(self.get(app, '/api/strategies?ranked=true'))
        unranked = Leaderboard.model_validate(self.get(app, '/api/strategies?ranked=false'))
        self.assertEqual((ranked.total, unranked.total), (0, 3))
        self.assertEqual(unranked.ranked_total, 0)
        self.get(app, '/api/strategies?limit=0', 422)
        self.get(app, '/api/strategies?limit=1001', 422)


if __name__ == '__main__':
    unittest.main()
