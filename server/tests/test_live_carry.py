"""Incremental carry engine: fed one day at a time, it must give paper_carry.replay's run."""
import datetime as dt
import os
import sys
import tempfile
import unittest

import numpy as np

from tests import live_fixtures as F
from trading_agents.live.carry_step import CarryStepper, days_from_series
from trading_agents.live.state import LiveStore

sys.path.insert(0, os.path.join(F.VENDOR, 'carry'))
import paper_carry  # noqa: E402


def fetcher_for(series):
    def fetch(coin, days):
        s = series[coin]
        return {'spot': {dt.date.fromisoformat(k): v for k, v in s['spot'].items()},
                'perp': {dt.date.fromisoformat(k): v for k, v in s['perp'].items()},
                'fund': {dt.date.fromisoformat(k): (v[0], v[1]) for k, v in s['fund'].items()}}
    return fetch


def replay(cand, series, today):
    return paper_carry.replay(cand, today=today, fetcher=fetcher_for(series))


def feed(stepper, days):
    out = []
    for d in days:
        out += stepper.step(d)
    return out


def synthetic_series(start, n, seed=0, coins=('BTC', 'ETH')):
    """Daily spot and perp closes and funding for n days after `start`, plus the day before."""
    rng = np.random.default_rng(seed)
    series = {}
    for i, coin in enumerate(coins):
        spot = (30000.0 if i == 0 else 2000.0) * np.exp(np.cumsum(rng.normal(0, 0.03, n + 1)))
        perp = spot * (1 + rng.normal(0, 0.001, n + 1))
        days = [(start + dt.timedelta(days=j - 1)).isoformat() for j in range(n + 1)]
        fund = {d: [float(rng.normal(3e-4, 2e-4)), bool(j > n - 6)] for j, d in enumerate(days) if j > 0}
        series[coin] = {'spot': dict(zip(days, map(float, spot))), 'perp': dict(zip(days, map(float, perp))),
                        'fund': fund}
    return series


class Golden(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cand = F.candidate('carry_btc_eth')
        cls.golden = F.golden('carry_btc_eth')
        cls.days = days_from_series(F.carry_series(), cls.cand['coins'])

    def test_day_by_day_equals_golden_run(self):
        s = CarryStepper('carry_btc_eth', self.cand)
        feed(s, self.days)
        run = s.to_run()
        self.assertEqual(run['equity'], self.golden['equity'])
        self.assertEqual(run['trades'], self.golden['trades'])
        self.assertEqual(run, self.golden)
        self.assertEqual(s.marks(), self.golden['equity'])
        self.assertEqual(s.trades(), self.golden['trades'])

    def test_restart_halfway_gives_the_same_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'live.sqlite')
            with LiveStore(path) as store:
                s = CarryStepper('carry_btc_eth', self.cand)
                feed(s, self.days[:5])
                store.save(s)
            with LiveStore(path) as store:
                s = CarryStepper.from_state(self.cand, store.load_state('carry', 'carry_btc_eth'))
            feed(s, self.days[5:])
        self.assertEqual(s.to_run(), self.golden)

    def test_changes_are_the_entry_trades_then_one_mark_per_day(self):
        s = CarryStepper('carry_btc_eth', self.cand)
        changes = feed(s, self.days)
        self.assertEqual([c['trade'] for c in changes if c['type'] == 'trade'], self.golden['trades'])
        marks = [[c['date'], c['equity']] for c in changes if c['type'] == 'mark']
        self.assertEqual(marks, self.golden['equity'])

    def test_no_run_before_the_first_day(self):
        s = CarryStepper('carry_btc_eth', self.cand)
        feed(s, self.days[:1])
        self.assertIsNone(s.to_run())
        self.assertEqual(s.position()['equity'], 10000.0 - 19.0)


class Synthetic(unittest.TestCase):
    start = dt.date(2025, 3, 1)

    def cand(self, coins=('BTC', 'ETH')):
        return dict(F.candidate('carry_btc_eth'), coins=list(coins), notional_per_coin=1 / len(coins),
                    trial_start=self.start.isoformat())

    def test_equals_replay(self):
        for coins in (('BTC', 'ETH'), ('ETH', 'SOL'), ('BTC',)):
            with self.subTest(coins=coins):
                series = synthetic_series(self.start, 40, seed=len(coins), coins=coins)
                cand = self.cand(coins)
                s = CarryStepper('c', cand)
                feed(s, days_from_series(series, coins))
                want = replay(cand, series, self.start + dt.timedelta(days=40))
                self.assertGreater(want['config']['estimated_funding_prints'], 0)
                self.assertEqual(s.to_run(), want)

    def test_missing_funding_counts_as_estimated_zero(self):
        series = synthetic_series(self.start, 10)
        del series['ETH']['fund'][(self.start + dt.timedelta(days=3)).isoformat()]
        cand = self.cand()
        s = CarryStepper('c', cand)
        feed(s, days_from_series(series, cand['coins']))
        self.assertEqual(s.to_run(), replay(cand, series, self.start + dt.timedelta(days=10)))

    def test_a_day_missing_a_leg_is_refused_and_the_run_stops_before_it(self):
        series = synthetic_series(self.start, 10)
        gap = (self.start + dt.timedelta(days=6)).isoformat()
        series['ETH']['perp'][gap] = None
        cand = self.cand()
        s = CarryStepper('c', cand)
        days = days_from_series(series, cand['coins'])
        i = next(i for i, d in enumerate(days) if d['date'] == gap)
        feed(s, days[:i])
        with self.assertRaises(ValueError):
            s.step(days[i])
        self.assertEqual(s.to_run(), replay(cand, series, self.start + dt.timedelta(days=10)))

    def test_skipped_day_is_refused(self):
        series = synthetic_series(self.start, 10)
        cand = self.cand()
        s = CarryStepper('c', cand)
        days = days_from_series(series, cand['coins'])
        feed(s, days[:4])
        with self.assertRaises(ValueError):
            s.step(days[5])

    def test_actual_funding_replaces_estimates(self):
        series = synthetic_series(self.start, 20)
        cand = self.cand()
        s = CarryStepper('c', cand)
        feed(s, days_from_series(series, cand['coins']))
        rng = np.random.default_rng(9)
        revised = {}
        for coin in cand['coins']:
            for d, (v, est) in series[coin]['fund'].items():
                if est:
                    series[coin]['fund'][d] = [float(rng.normal(3e-4, 2e-4)), False]
                    revised.setdefault(d, {})[coin] = series[coin]['fund'][d]
        changes = s.revise_funding(revised)
        want = replay(cand, series, self.start + dt.timedelta(days=20))
        self.assertEqual(want['config']['estimated_funding_prints'], 0)
        self.assertEqual(s.to_run(), want)
        first = min(revised)
        self.assertEqual([[c['date'], c['equity']] for c in changes],
                         [p for p in want['equity'] if p[0] >= first])


if __name__ == '__main__':
    unittest.main()
