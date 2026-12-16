"""Incremental velez_gate engine: fed one hourly bar at a time, it must give the batch engine's run."""
import os
import tempfile
import unittest

import numpy as np

from tests import live_fixtures as F
from trading_agents.live import velez_gate_step as V
from trading_agents.live.state import LiveStore
from trading_agents.live.vendored import velez_gate

DAY = 24


def feed(stepper, bars):
    out = []
    for b in bars:
        out += stepper.step(b)
    return out


def day_index(bars, start_ms):
    return next(i for i, b in enumerate(bars) if b['btc'][0] >= start_ms)


def prefix_trades(full, cut_time):
    """The batch run's trades as of a run that stops before `cut_time`: later exits are still open."""
    out = []
    for t in full['trades']:
        if t['entry_time'] >= cut_time:
            continue
        if t['exit_time'] is not None and t['exit_time'] >= cut_time:
            t = dict(t, exit_time=None, exit_price=None, pnl=None, fee=None)
        out.append(t)
    return out


class Vendored(unittest.TestCase):
    """Per-bar pieces against the vendored array functions, on the recorded fixtures."""

    @classmethod
    def setUpClass(cls):
        cls.vg = velez_gate()
        cls.btc, cls.eth, cls.funding = F.market_arrays()
        cls.bars = V.hourly_inputs(cls.btc, cls.eth, cls.funding, bar='1h')

    def test_hourly_bars_are_the_vendored_resample(self):
        h = self.vg.resample(self.btc, 12)
        self.assertEqual(len(self.bars), len(h))
        self.assertTrue(np.array_equal(np.array([b['btc'] for b in self.bars]), h))

    def test_hourly_bars_fed_a_day_at_a_time_are_the_same(self):
        days = [self.btc[i:i + 288] for i in range(0, len(self.btc), 288)]
        h = np.concatenate([self.vg.resample(d, 12) for d in days])
        self.assertTrue(np.array_equal(h, self.vg.resample(self.btc, 12)))

    def test_funding_prints_arrive_once_and_by_their_bar(self):
        got = [p for b in self.bars for p in b['funding']]
        last = self.bars[-1]['btc'][0]
        self.assertEqual(got, [list(map(float, r)) for r in self.funding if r[0] <= last])
        for b in self.bars[1:]:
            self.assertTrue(all(p[0] <= b['btc'][0] for p in b['funding']))

    def test_features_and_regimes_equal_build_features_bar_by_bar(self):
        names = self.vg.feature_names('all')
        with tempfile.TemporaryDirectory() as tmp:
            np.save(os.path.join(tmp, 'ethusdt_5m.npy'), self.eth)
            np.save(os.path.join(tmp, 'btcusdt_funding.npy'), self.funding)
            data, self.vg.DATA = self.vg.DATA, tmp
            try:
                h = self.vg.resample(self.btc, 12)
                X, labels = self.vg.build_features(h, names)
            finally:
                self.vg.DATA = data
        REG = self.vg.regimes(*(np.ascontiguousarray(h[:, i]) for i in (1, 2, 3, 4)))
        f = V.Features(names, bar='1h')
        self.assertEqual(f.labels, labels)
        for i, b in enumerate(self.bars):
            r, x = f.update(b)
            self.assertEqual(r, REG[i], i)
            self.assertEqual(x, X[i].tolist(), i)

    def test_first_bar_without_an_eth_bar_is_refused(self):
        f = V.Features(['cross'], bar='1h')
        with self.assertRaises(ValueError):
            f.update(dict(self.bars[0], eth=[], funding=[[self.bars[0]['btc'][0] - 1, 1e-4]]))
        self.assertEqual(f.n, 0)

    def test_late_inputs_are_refused(self):
        s = V.VelezGateStepper('hourly_5x', F.candidate('hourly_5x'))
        feed(s, self.bars[:100])
        with self.assertRaises(V.LateInput):
            s.step(dict(self.bars[100], funding=[[self.bars[50]['btc'][0], 1e-4]]))
        with self.assertRaises(V.LateInput):
            s.step(self.bars[99])


class Golden(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        btc, eth, funding = F.market_arrays()
        cls.bars = V.hourly_inputs(btc, eth, funding, bar='1h')
        cls.cand = F.candidate('hourly_5x')
        cls.golden = F.golden('hourly_5x')
        cls.stepper = V.VelezGateStepper('hourly_5x', cls.cand)
        cls.changes = feed(cls.stepper, cls.bars)

    def test_bar_by_bar_equals_golden_run(self):
        run = self.stepper.to_run()
        self.assertEqual(run['equity'], self.golden['equity'])
        self.assertEqual(run['trades'], self.golden['trades'])
        self.assertEqual(run, self.golden)
        self.assertEqual(self.stepper.marks(), self.golden['equity'])

    def test_restart_mid_day_gives_the_same_run(self):
        a = day_index(self.bars, self.stepper.start_ms)
        for cut in (a - 5, a + 4 * DAY + 7, len(self.bars) - 30):
            with self.subTest(cut=cut), tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, 'live.sqlite')
                with LiveStore(path) as store:
                    s = V.VelezGateStepper('hourly_5x', self.cand)
                    first = feed(s, self.bars[:cut])
                    store.save(s)
                with LiveStore(path) as store:
                    s = V.VelezGateStepper.from_state(self.cand, store.load_state('velez_gate', 'hourly_5x'))
                rest = feed(s, self.bars[cut:])
                self.assertEqual(s.to_run(), self.golden)
                self.assertEqual(first + rest, self.changes)

    def test_changes_are_daily_marks_and_trade_opens_and_closes(self):
        marks = [[c['date'], c['equity']] for c in self.changes if c['type'] == 'mark']
        self.assertEqual(marks, self.golden['equity'])
        bench = [[c['date'], c['benchmark']] for c in self.changes if c['type'] == 'mark']
        self.assertEqual(bench, self.golden['benchmark']['equity'])
        trades = [c for c in self.changes if c['type'] == 'trade']
        self.assertEqual(len(trades), 2 * len(self.golden['trades']) - (self.golden['trades'][-1]['exit_time'] is None))
        last = {}
        for c in trades:
            last[c['index']] = c['trade']
        self.assertEqual([last[i] for i in sorted(last)], self.golden['trades'])

    def test_partial_day_shows_intraday_state_but_not_in_the_run(self):
        a = day_index(self.bars, self.stepper.start_ms)
        trade = self.golden['trades'][0]
        # stop a few hours after the first entry, mid-day
        k = next(i for i, b in enumerate(self.bars) if V.iso_time(b['btc'][0]) == trade['entry_time']) + 3
        s = V.VelezGateStepper('hourly_5x', self.cand)
        feed(s, self.bars[:k + 1])
        p = s.position()
        self.assertEqual(p['side'], trade['side'])
        self.assertEqual(round(p['entry_price'], 2), trade['entry_price'])
        self.assertEqual(round(p['notional'], 2), trade['notional'])
        self.assertEqual(p['time'], V.iso_time(self.bars[k]['btc'][0]))
        close = self.bars[k]['btc'][4]
        self.assertEqual(p['unrealised_pnl'], p['notional'] * (close - p['entry_price']) / p['entry_price'] * 1)
        days = (k + 1 - a) // DAY
        run = s.to_run()
        self.assertEqual(run['equity'], self.golden['equity'][:days])
        self.assertEqual(run['trades'], [])
        self.assertEqual(s.trades()[0]['entry_time'], trade['entry_time'])
        self.assertIsNone(s.trades()[0]['exit_time'])


class Synthetic(unittest.TestCase):
    """The vendored synthetic market, with the frozen genome and random ones that trade often."""

    @classmethod
    def setUpClass(cls):
        syn = F.synthetic_batch()
        cls.bars = V.hourly_inputs(syn['btc'], syn['eth'], syn['funding'], bar='1h')
        cls.runs = [r for r in syn['runs'] if r['engine'] == 'velez_gate']

    def test_each_genome_equals_batch(self):
        self.assertGreater(sum(len(r['run']['trades']) for r in self.runs), 200)
        for r in self.runs:
            with self.subTest(r['candidate']['name']):
                s = V.VelezGateStepper('h', r['candidate'])
                feed(s, self.bars)
                self.assertEqual(s.to_run(), r['run'])

    def test_restart_halfway_each_genome(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'live.sqlite')
            cut = len(self.bars) - 30 * DAY - 11
            for i, r in enumerate(self.runs):
                with self.subTest(r['candidate']['name']):
                    with LiveStore(path) as store:
                        s = V.VelezGateStepper(f'h{i}', r['candidate'])
                        feed(s, self.bars[:cut])
                        store.save(s)
                    with LiveStore(path) as store:
                        s = V.VelezGateStepper.from_state(r['candidate'], store.load_state('velez_gate', f'h{i}'))
                    feed(s, self.bars[cut:])
                    self.assertEqual(s.to_run(), r['run'])

    def test_run_cut_at_any_whole_day_is_the_batch_prefix(self):
        r = max(self.runs, key=lambda r: len(r['run']['trades']))
        full = r['run']
        s = V.VelezGateStepper('h', r['candidate'])
        a = day_index(self.bars, s.start_ms)
        fee = r['candidate']['fee']
        for days in (2, 17, 41):
            with self.subTest(days=days):
                s = V.VelezGateStepper('h', r['candidate'])
                feed(s, self.bars[:a + days * DAY])
                run = s.to_run()
                self.assertEqual(run['equity'], full['equity'][:days])
                self.assertEqual(run['benchmark']['equity'], full['benchmark']['equity'][:days])
                cut = V.iso_time(self.bars[a + days * DAY]['btc'][0])
                want = prefix_trades(full, cut)
                for t in want:
                    if t['fee'] is None:
                        t['fee'] = round(t['notional'] * fee, 2)
                self.assertEqual(run['trades'], want)


if __name__ == '__main__':
    unittest.main()
