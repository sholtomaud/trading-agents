"""Incremental trend engine: fed one daily close at a time, it must give the batch engine's run."""
import os
import tempfile
import unittest

from tests import live_fixtures as F
from trading_agents.live.state import LiveStore
from trading_agents.live.trend_step import TrendStepper, daily_closes


def days_of(btc5m):
    T, C = daily_closes(btc5m)
    if T[-1] % 86_400_000 < 86_100_000:   # incomplete last day, as paper.py drops it
        T, C = T[:-1], C[:-1]
    return list(zip(T.tolist(), C.tolist()))


def feed(stepper, days):
    changes = []
    for d in days:
        changes += stepper.step(d)
    return changes


class Golden(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        btc, _, _ = F.market_arrays()
        cls.days = days_of(btc)
        cls.cand = F.candidate('trend_1d')
        cls.golden = F.golden('trend_1d')

    def test_bar_by_bar_equals_golden_run(self):
        s = TrendStepper('trend_1d', self.cand)
        feed(s, self.days)
        run = s.to_run()
        self.assertEqual(run['equity'], self.golden['equity'])
        self.assertEqual(run['trades'], self.golden['trades'])
        self.assertEqual(run, self.golden)
        self.assertEqual(s.marks(), self.golden['equity'])

    def test_restart_halfway_gives_the_same_run(self):
        half = len(self.days) - 7
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'live.sqlite')
            with LiveStore(path) as store:
                s = TrendStepper('trend_1d', self.cand)
                feed(s, self.days[:half])
                store.save(s)
            with LiveStore(path) as store:
                s = TrendStepper.from_state(self.cand, store.load_state('trend', 'trend_1d'))
                feed(s, self.days[half:])
        self.assertEqual(s.to_run(), self.golden)

    def test_marks_stream_one_per_day_from_trial_start(self):
        s = TrendStepper('trend_1d', self.cand)
        marks = [c for c in feed(s, self.days) if c['type'] == 'mark']
        self.assertEqual([[m['date'], m['equity']] for m in marks], self.golden['equity'])
        self.assertEqual([[m['date'], m['benchmark']] for m in marks], self.golden['benchmark']['equity'])
        self.assertTrue(all(m['trial_id'] == 'trend_1d' for m in marks))

    def test_no_run_until_three_days(self):
        s = TrendStepper('trend_1d', self.cand)
        start = s.start_ms
        first = next(i for i, (t, _) in enumerate(self.days) if t >= start)
        feed(s, self.days[:first + 2])
        self.assertIsNone(s.to_run())
        s.step(self.days[first + 2])
        self.assertEqual(len(s.to_run()['equity']), 3)

    def test_out_of_order_day_is_refused(self):
        s = TrendStepper('trend_1d', self.cand)
        feed(s, self.days[:10])
        with self.assertRaises(ValueError):
            s.step(self.days[5])

    def test_position_shows_exposure_and_equity_at_last_close(self):
        s = TrendStepper('trend_1d', self.cand)
        feed(s, self.days)
        p = s.position()
        self.assertEqual(p['date'], self.golden['window']['end'])
        self.assertEqual(p['equity'], self.golden['equity'][-1][1])
        self.assertEqual(p['exposure'], 0.0)


class Synthetic(unittest.TestCase):
    """The vendored synthetic market, with the frozen genome and random ones that trade."""

    @classmethod
    def setUpClass(cls):
        syn = F.synthetic_batch()
        cls.days = days_of(syn['btc'])
        cls.runs = [r for r in syn['runs'] if r['engine'] == 'trend']

    def test_each_genome_equals_batch(self):
        self.assertGreater(sum(len(r['run']['trades']) for r in self.runs), 20)
        for r in self.runs:
            with self.subTest(r['candidate']['name']):
                s = TrendStepper('t', r['candidate'])
                feed(s, self.days)
                self.assertEqual(s.to_run(), r['run'])

    def test_restart_halfway_each_genome(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'live.sqlite')
            half = len(self.days) - 60
            for i, r in enumerate(self.runs):
                with self.subTest(r['candidate']['name']):
                    with LiveStore(path) as store:
                        s = TrendStepper(f't{i}', r['candidate'])
                        feed(s, self.days[:half])
                        store.save(s)
                    with LiveStore(path) as store:
                        s = TrendStepper.from_state(r['candidate'], store.load_state('trend', f't{i}'))
                    feed(s, self.days[half:])
                    self.assertEqual(s.to_run(), r['run'])

    def test_run_ending_on_a_trade_day_is_the_prefix_of_the_full_run(self):
        # marks are causal, so a run cut at any day is the full run's prefix; cut where a trade is decided
        r = max(self.runs, key=lambda r: len(r['run']['trades']))
        full = r['run']
        start = next(i for i, (t, _) in enumerate(self.days) if t >= TrendStepper('t', r['candidate']).start_ms)
        for trade in full['trades'][1:4]:
            with self.subTest(trade['entry_time']):
                k = start + [p[0] for p in full['equity']].index(trade['entry_time'][:10])
                s = TrendStepper('t', r['candidate'])
                feed(s, self.days[:k + 1])
                run = s.to_run()
                n = k - start + 1
                self.assertEqual(run['equity'], full['equity'][:n])
                self.assertEqual(run['benchmark']['equity'], full['benchmark']['equity'][:n])
                self.assertEqual(run['trades'], [t for t in full['trades'] if t['entry_time'] < trade['entry_time']])
                self.assertEqual(s.trades()[-1], trade)

    def test_trades_stream_as_decided(self):
        r = max(self.runs, key=lambda r: len(r['run']['trades']))
        s = TrendStepper('t', r['candidate'])
        trades = [c['trade'] for c in feed(s, self.days) if c['type'] == 'trade']
        # the batch run ends at the last close; a decision made at that close is in trades() only
        self.assertEqual(trades[:len(r['run']['trades'])], r['run']['trades'])
        self.assertEqual(s.trades(), trades)


if __name__ == '__main__':
    unittest.main()
