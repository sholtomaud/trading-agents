"""Work package 2: market data from the recorded fixtures or the Binance archive, never the network in tests."""
import datetime as dt
import json
import os
import subprocess
import tempfile
import unittest

import numpy as np

from trading_agents import market as M

from tests.helpers import ROOT

FIXTURES = os.path.join(ROOT, 'fixtures', 'market')
D14, D15 = dt.date(2026, 12, 14), dt.date(2026, 12, 15)
NOW = dt.datetime(2026, 12, 16, 3, 0, tzinfo=dt.timezone.utc)


def end_ms(day):
    return int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc).timestamp() * 1000) + M.DAY_MS


class Fixtures(unittest.TestCase):
    def test_latest_day_is_the_recorded_cutoff(self):
        self.assertEqual(M.FixtureMarket().latest_day(), D15)

    def test_cutoff_pretends_the_archive_ends_earlier(self):
        m = M.FixtureMarket(cutoff=D14)
        self.assertEqual(m.latest_day(), D14)
        data = m.load(D14)
        self.assertEqual(data.day, D14)
        for key in ('btc', 'eth'):
            self.assertEqual(int(data.arrays[key][-1, 0]), end_ms(D14) - 300_000)
        self.assertTrue(all(int(t) < end_ms(D14) for t in data.arrays['funding'][:, 0]))
        for coin, s in data.carry.items():
            self.assertEqual(max(s['spot']), '2026-12-14', coin)
            self.assertEqual(max(s['fund']), '2026-12-14', coin)

    def test_a_later_cutoff_than_recorded_is_capped(self):
        self.assertEqual(M.FixtureMarket(cutoff=dt.date(2027, 1, 1)).latest_day(), D15)

    def test_loading_past_the_cutoff_fails(self):
        with self.assertRaises(M.MarketError):
            M.FixtureMarket(cutoff=D14).load(D15)

    def test_full_load_matches_the_recorded_files(self):
        data = M.FixtureMarket().load(D15)
        z = np.load(os.path.join(FIXTURES, 'velez_5m.npz'))
        for key in ('btc', 'eth', 'funding'):
            np.testing.assert_array_equal(data.arrays[key], z[key])
        with open(os.path.join(FIXTURES, 'carry_series.json')) as f:
            self.assertEqual(data.carry, json.load(f)['series'])


class FakeArchive:
    """Stands in for data.binance.vision: `paper.py fetch` writes the fixture arrays, carry reads the fixtures."""

    def __init__(self, last_day=D15, fail=False, published=None):
        self.last_day, self.fail = last_day, fail
        self.published = published if published is not None else {D14, D15}
        self.calls = []
        self.fixtures = M.FixtureMarket()

    def runner(self, argv, env):
        self.calls.append(argv)
        if self.fail:
            raise subprocess.CalledProcessError(1, argv, stderr='urlopen error')
        data = self.fixtures.load(self.last_day)
        data.write_npy(env['VELEZ_PAPER_DATA'])

    def carry_series(self, coin, first, last):
        s = self.fixtures.load(self.last_day).carry[coin]
        return {k: {d: v for d, v in s[k].items() if first.isoformat() <= d <= last.isoformat()} for k in s}

    def exists(self, url):
        self.calls.append(url)
        return any(d.isoformat() in url for d in self.published)


def archive(fake, workdir):
    return M.ArchiveMarket(workdir, runner=fake.runner, carry_series=fake.carry_series, exists=fake.exists,
                           clock=lambda: NOW)


class Archive(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_latest_day_probes_the_daily_files(self):
        fake = FakeArchive()
        self.assertEqual(archive(fake, self.tmp.name).latest_day(), D15)
        self.assertTrue(all(u.startswith(M.BASE_URL) for u in fake.calls))
        self.assertTrue(any('BTCUSDT-5m-2026-12-15.zip' in u for u in fake.calls))

    def test_latest_day_steps_back_while_yesterday_is_unpublished(self):
        fake = FakeArchive(published={D14})
        self.assertEqual(archive(fake, self.tmp.name).latest_day(), D14)

    def test_nothing_published_recently_is_none(self):
        self.assertIsNone(archive(FakeArchive(published=set()), self.tmp.name).latest_day())

    def test_probe_errors_are_market_errors(self):
        def broken(url):
            raise OSError('connection reset')
        m = M.ArchiveMarket(self.tmp.name, exists=broken, clock=lambda: NOW)
        with self.assertRaises(M.MarketError):
            m.latest_day()

    def test_load_runs_paper_fetch_and_matches_the_fixtures(self):
        fake = FakeArchive()
        data = archive(fake, self.tmp.name).load(D15)
        argv = fake.calls[0]
        self.assertEqual(argv[-1], 'fetch')
        self.assertTrue(argv[-2].endswith(os.path.join('realdata', 'paper.py')))
        want = M.FixtureMarket().load(D15)
        for key in ('btc', 'eth', 'funding'):
            np.testing.assert_array_equal(data.arrays[key], want.arrays[key])
        self.assertEqual(data.carry, want.carry)

    def test_load_truncates_to_the_requested_day(self):
        data = archive(FakeArchive(), self.tmp.name).load(D14)
        self.assertEqual(int(data.arrays['btc'][-1, 0]), end_ms(D14) - 300_000)
        self.assertEqual(max(data.carry['BTC']['spot']), '2026-12-14')

    def test_a_failed_download_is_a_market_error(self):
        with self.assertRaises(M.MarketError):
            archive(FakeArchive(fail=True), self.tmp.name).load(D15)

    def test_a_missing_day_is_a_market_error(self):
        with self.assertRaises(M.MarketError) as cm:
            archive(FakeArchive(last_day=D14), self.tmp.name).load(D15)
        self.assertIn('2026-12-15', str(cm.exception))

    def test_download_scratch_space_is_removed(self):
        archive(FakeArchive(), self.tmp.name).load(D15)
        self.assertEqual(os.listdir(self.tmp.name), [])


if __name__ == '__main__':
    unittest.main()
