"""Work package 1: the REST endpoints of docs/schema-v0.md, served from fixtures/golden."""
import json
import os
import unittest

from fastapi.testclient import TestClient

from tests.helpers import GOLDEN, TRIAL_IDS, stub_app


class StubApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(stub_app())

    def get(self, path, status=200):
        r = self.client.get(path)
        self.assertEqual(r.status_code, status, r.text)
        return r

    def test_trials_lists_the_three_candidates_without_series(self):
        trials = self.get('/api/trials').json()
        self.assertEqual(sorted(t['id'] for t in trials), TRIAL_IDS)
        for t in trials:
            self.assertNotIn('equity', t)
            self.assertNotIn('benchmark', t)
            self.assertEqual(t['status'], 'running')
            self.assertEqual(t['data_as_of'], '2026-12-15')

    def test_run_is_the_golden_file_byte_for_byte(self):
        for tid in TRIAL_IDS:
            with self.subTest(tid):
                r = self.get(f'/api/trials/{tid}/run')
                self.assertEqual(r.headers['content-type'], 'application/json')
                with open(os.path.join(GOLDEN, f'forward_{tid}.json'), 'rb') as f:
                    self.assertEqual(r.content, f.read())

    def test_trial_carries_the_run_series_and_candidate_details(self):
        t = self.get('/api/trials/trend_1d').json()
        with open(os.path.join(GOLDEN, 'forward_trend_1d.json')) as f:
            run = json.load(f)
        self.assertEqual(t['equity'], run['equity'])
        self.assertEqual(t['benchmark'], run['benchmark'])
        self.assertEqual((t['engine'], t['bar'], t['planned_days'], t['start_capital']), ('trend', '1d', 90, 10000.0))
        self.assertEqual(t['trial_start'], '2026-12-02')
        self.assertFalse(t['estimated'])

    def test_carry_trial(self):
        t = self.get('/api/trials/carry_btc_eth').json()
        self.assertEqual((t['engine'], t['bar']), ('carry', None))
        self.assertTrue(t['estimated'])
        self.assertTrue(t['caveat'])
        self.assertEqual([p['symbol'] for p in t['open_positions']], ['BTC', 'ETH'])
        self.assertEqual(t['fees_paid'], 38.0)

    def test_trades_filter_by_state(self):
        all_ = self.get('/api/trials/hourly_5x/trades').json()
        closed = self.get('/api/trials/hourly_5x/trades?state=closed').json()
        opened = self.get('/api/trials/hourly_5x/trades?state=open').json()
        self.assertEqual(len(all_), len(closed) + len(opened))
        self.assertEqual([t['index'] for t in all_], list(range(len(all_))))
        self.assertTrue(all(t['exit_time'] for t in closed))
        self.assertTrue(all(t['symbol'] == 'BTCUSDT' and t['trial_id'] == 'hourly_5x' for t in all_))
        self.get('/api/trials/hourly_5x/trades?state=sideways', status=422)

    def test_unknown_trial_is_404(self):
        for path in ('/api/trials/nope', '/api/trials/nope/run', '/api/trials/nope/trades'):
            self.get(path, status=404)

    def test_events_are_newest_first_and_page_by_seq(self):
        evs = self.get('/api/events?limit=5').json()
        self.assertEqual(len(evs), 5)
        seqs = [e['seq'] for e in evs]
        self.assertEqual(seqs, sorted(seqs, reverse=True))
        older = self.get(f'/api/events?limit=5&before_seq={seqs[-1]}').json()
        self.assertTrue(all(e['seq'] < seqs[-1] for e in older))
        kinds = {e['kind'] for e in self.get('/api/events?limit=1000').json()}
        self.assertTrue({'trial_started', 'position_opened', 'position_closed', 'day_closed'} <= kinds)

    def test_candidates_omit_the_genome(self):
        cands = self.get('/api/candidates').json()
        self.assertEqual(sorted(c['id'] for c in cands), TRIAL_IDS)
        self.assertTrue(all('genome' not in c for c in cands))

    def test_health(self):
        s = self.get('/api/health').json()
        self.assertEqual((s['mode'], s['feed'], s['data_as_of']), ('paper', 'ok', '2026-12-15'))

    def test_generated_docs(self):
        self.get('/docs')
        self.get('/redoc')
        self.assertEqual(self.get('/asyncapi.json').json()['asyncapi'], '3.0.0')


class WaitingTrial(unittest.TestCase):
    def test_a_candidate_with_no_run_yet_is_waiting(self):
        import tempfile
        with tempfile.TemporaryDirectory() as empty:
            client = TestClient(stub_app(runs_dir=empty))
            t = client.get('/api/trials/trend_1d').json()
            self.assertEqual((t['status'], t['equity'], t['trade_count']), ('waiting', [], 0))
            self.assertEqual(client.get('/api/trials/trend_1d/run').status_code, 404)


if __name__ == '__main__':
    unittest.main()
