"""Work package 9: a multi-symbol cache of the Binance archive.

Archive downloads are cached per month and reused, checked against a sha256 manifest on every
read, evicted least-recently-used beyond a disk cap, and served offline from fixtures/market in
tests. Nothing here touches the network.
"""
import datetime as dt
import io
import os
import tempfile
import unittest
import zipfile

import numpy as np

from trading_agents import config
from trading_agents.lab import data as D
from trading_agents.lab.types import Bars, Funding

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 16, 3, 0, tzinfo=UTC)


def fixture_arrays():
    with np.load(os.path.join(config.REPO_ROOT, 'fixtures', 'market', 'velez_5m.npz')) as z:
        return {k: z[k] for k in ('btc', 'eth', 'funding')}


def ms(day):
    return int(dt.datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp() * 1000)


class Counting:
    """Wraps an archive and records every URL fetched."""

    def __init__(self, inner):
        self.inner = inner
        self.urls = []

    def fetch(self, url):
        self.urls.append(url)
        return self.inner.fetch(url)

    def list(self, prefix):
        return self.inner.list(prefix)


class Offline:
    def fetch(self, url):
        raise AssertionError(f'unexpected download {url}')

    def list(self, prefix):
        raise AssertionError(f'unexpected listing {prefix}')


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = fixture_arrays()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.clock = Clock()
        self.archive = Counting(D.FixtureArchive())

    def cache(self, archive=None, **kw):
        c = D.SymbolCache(self.root, archive or self.archive, clock=self.clock, **kw)
        self.addCleanup(c.close)
        return c


class FixtureBars(Base):
    def test_five_minute_spot_bars_match_the_fixtures_exactly(self):
        b = self.cache().bars('BTCUSDT', '5m', 'spot', dt.date(2026, 3, 1), dt.date(2026, 12, 16))
        self.assertIsInstance(b, Bars)
        self.assertEqual((b.symbol, b.interval, b.market), ('BTCUSDT', '5m', 'spot'))
        self.assertTrue(np.array_equal(b.data, self.fx['btc']))
        monthly = [u for u in self.archive.urls if '/monthly/' in u]
        daily = [u for u in self.archive.urls if '/daily/' in u]
        self.assertEqual(len(monthly), 9)     # March to November
        self.assertEqual(len(daily), 15)      # December 1 to 15: the month is not over
        self.assertTrue(monthly[0].startswith(D.BASE_URL + '/spot/monthly/klines/BTCUSDT/5m/BTCUSDT-5m-2026-03'))

    def test_window_is_half_open(self):
        b = self.cache().bars('ETHUSDT', '5m', 'spot', dt.date(2026, 6, 10), dt.date(2026, 6, 12))
        self.assertEqual(len(b.data), 2 * 288)
        self.assertEqual(int(b.data[0, 0]), ms(dt.date(2026, 6, 10)))
        self.assertEqual(int(b.data[-1, 0]), ms(dt.date(2026, 6, 12)) - 300_000)
        e = self.fx['eth']
        want = e[(e[:, 0] >= ms(dt.date(2026, 6, 10))) & (e[:, 0] < ms(dt.date(2026, 6, 12)))]
        self.assertTrue(np.array_equal(b.data, want))

    def test_hourly_and_daily_bars_are_resampled_by_the_fixture_archive(self):
        c = self.cache()
        h = c.bars('BTCUSDT', '1h', 'spot', dt.date(2026, 4, 1), dt.date(2026, 4, 2))
        five = self.fx['btc'][(self.fx['btc'][:, 0] >= ms(dt.date(2026, 4, 1)))][:12]
        self.assertEqual(h.data.shape, (24, 7))
        self.assertEqual(list(h.data[0]), [five[0, 0], five[0, 1], five[:, 2].max(), five[:, 3].min(), five[-1, 4],
                                           five[:, 5].sum(), five[:, 6].sum()])
        d = c.bars('BTCUSDT', '1d', 'spot', dt.date(2026, 4, 1), dt.date(2026, 5, 1))
        self.assertEqual(len(d.data), 30)

    def test_symbols_and_markets_the_fixtures_lack_are_empty(self):
        c = self.cache()
        for args in (('SOLUSDT', '5m', 'spot'), ('BTCUSDT', '5m', 'perp')):
            with self.subTest(args):
                b = c.bars(*args, dt.date(2026, 5, 1), dt.date(2026, 5, 3))
                self.assertEqual(b.data.shape, (0, 7))

    def test_funding_matches_the_fixtures(self):
        f = self.cache().funding('BTCUSDT', dt.date(2026, 2, 1), dt.date(2026, 12, 1))
        self.assertIsInstance(f, Funding)
        self.assertTrue(np.array_equal(f.data, self.fx['funding']))

    def test_bad_names_are_refused(self):
        c = self.cache()
        for args in (('../etc', '5m', 'spot'), ('btcusdt', '5m', 'spot'), ('BTCUSDT', '7m', 'spot'),
                     ('BTCUSDT', '5m', 'options')):
            with self.subTest(args), self.assertRaises(ValueError):
                c.bars(*args, dt.date(2026, 5, 1), dt.date(2026, 5, 2))


class Reuse(Base):
    def test_verified_months_are_never_downloaded_again(self):
        self.cache().bars('BTCUSDT', '5m', 'spot', dt.date(2026, 3, 1), dt.date(2026, 12, 16))
        again = self.cache(archive=Offline())
        b = again.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 3, 1), dt.date(2026, 12, 16))
        self.assertTrue(np.array_equal(b.data, self.fx['btc']))

    def test_a_corrupt_month_is_detected_and_downloaded_again(self):
        c = self.cache()
        c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 4, 1), dt.date(2026, 5, 1))
        path = os.path.join(self.root, 'market', 'spot', '5m', 'BTCUSDT', '2026-04.npy')
        with open(path, 'r+b') as f:
            f.seek(-8, os.SEEK_END)
            f.write(b'\x00' * 8)
        self.archive.urls.clear()
        b = c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 4, 1), dt.date(2026, 5, 1))
        self.assertEqual(len(self.archive.urls), 1)
        self.assertEqual(len(b.data), 30 * 288)
        self.assertEqual(c.verify(), [])

    def test_the_current_month_fetches_only_new_days(self):
        self.clock.now = dt.datetime(2026, 12, 10, 3, 0, tzinfo=UTC)
        c = self.cache()
        b = c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 12, 1), dt.date(2026, 12, 16))
        self.assertEqual(len(b.data), 9 * 288)
        self.archive.urls.clear()
        b = c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 12, 1), dt.date(2026, 12, 16))
        self.assertEqual(self.archive.urls, [])            # checked within the hour: no new requests
        self.clock.now = NOW
        b = c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 12, 1), dt.date(2026, 12, 16))
        self.assertEqual(len(b.data), 15 * 288)
        self.assertEqual([u[-15:] for u in self.archive.urls],
                         [f'-2026-12-{d:02d}.zip' for d in range(10, 16)])

    def test_a_month_read_from_daily_files_keeps_its_days_and_later_takes_the_monthly_file(self):
        class NoMonthly(Counting):
            def fetch(self, url):
                blob = super().fetch(url)
                return None if '/monthly/' in url and self.block else blob

        archive = NoMonthly(D.FixtureArchive())
        archive.block = True
        self.clock.now = dt.datetime(2026, 12, 3, 3, 0, tzinfo=UTC)   # November is over, its zip not out yet
        c = self.cache(archive=archive)
        b = c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 11, 1), dt.date(2026, 12, 1))
        self.assertEqual(len(b.data), 30 * 288)
        self.clock.now = dt.datetime(2026, 12, 12, 3, 0, tzinfo=UTC)  # settled, and still no monthly zip
        archive.urls.clear()
        b = c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 11, 1), dt.date(2026, 12, 1))
        self.assertEqual(len(b.data), 30 * 288)                       # the daily data is kept
        self.assertEqual(len(archive.urls), 1)                        # one more try for the monthly zip
        archive.urls.clear()
        c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 11, 1), dt.date(2026, 12, 1))
        self.assertEqual(archive.urls, [])                            # complete now

    def test_an_ended_month_upgrades_to_its_monthly_file(self):
        class Late(Counting):
            def fetch(self, url):
                blob = super().fetch(url)
                return None if '/monthly/' in url and self.block else blob

        archive = Late(D.FixtureArchive())
        archive.block = True
        self.clock.now = dt.datetime(2026, 12, 2, 3, 0, tzinfo=UTC)
        c = self.cache(archive=archive)
        c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 11, 1), dt.date(2026, 12, 1))
        archive.block = False
        archive.urls.clear()
        self.clock.now = dt.datetime(2026, 12, 4, 3, 0, tzinfo=UTC)
        b = c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 11, 1), dt.date(2026, 12, 1))
        self.assertEqual(len(b.data), 30 * 288)
        self.assertEqual(len(archive.urls), 1)
        self.assertIn('/monthly/', archive.urls[0])
        archive.urls.clear()
        self.clock.now = dt.datetime(2026, 12, 5, 3, 0, tzinfo=UTC)
        c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 11, 1), dt.date(2026, 12, 1))
        self.assertEqual(archive.urls, [])

    def test_a_settled_month_without_a_file_is_remembered_as_empty(self):
        c = self.cache()
        b = c.bars('BTCUSDT', '5m', 'spot', dt.date(2025, 12, 20), dt.date(2026, 3, 2))
        self.assertEqual(len(b.data), 288)
        self.assertEqual(len(self.archive.urls), 4)          # Dec, Jan, Feb missing; March
        self.archive.urls.clear()
        c.bars('BTCUSDT', '5m', 'spot', dt.date(2025, 12, 20), dt.date(2026, 3, 2))
        self.assertEqual(self.archive.urls, [])

    def test_months_after_today_are_not_requested(self):
        c = self.cache()
        b = c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 12, 14), dt.date(2027, 3, 1))
        self.assertEqual(len(b.data), 2 * 288)
        self.assertFalse(any('2027' in u for u in self.archive.urls))


class DiskCap(Base):
    def test_least_recently_used_months_are_evicted(self):
        month = 30 * 288 * 7 * 8 + 128
        c = self.cache(max_bytes=int(3.5 * month))
        for m in (3, 4, 5):
            c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, m, 1), dt.date(2026, m, 2))
        c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 3, 1), dt.date(2026, 3, 2))   # March is used again
        c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 6, 1), dt.date(2026, 6, 2))
        files = sorted(os.listdir(os.path.join(self.root, 'market', 'spot', '5m', 'BTCUSDT')))
        self.assertEqual(files, ['2026-03.npy', '2026-05.npy', '2026-06.npy'])
        self.assertLessEqual(c.usage(), int(3.5 * month))

    def test_months_needed_by_the_current_request_are_kept(self):
        c = self.cache(max_bytes=1)
        b = c.bars('BTCUSDT', '5m', 'spot', dt.date(2026, 3, 1), dt.date(2026, 5, 1))
        self.assertEqual(len(b.data), 61 * 288)


class Universe(Base):
    LISTING = {
        'data/spot/daily/klines/': ['AAAUSDT', 'BBBUSDT', 'CCCUSDT', 'USDCUSDT', 'DDDBTC', 'OLDUSDT', 'EEEUSDT',
                                    'bad/../USDT'],
        'data/futures/um/daily/klines/': ['AAAUSDT', 'BBBUSDT', 'CCCUSDT', 'USDCUSDT', 'DDDBTC', 'OLDUSDT',
                                          '1000EEEUSDT'],
    }
    VOLUME = {'AAAUSDT': 5.0, 'BBBUSDT': 50.0, 'CCCUSDT': 20.0, 'USDCUSDT': 999.0, 'DDDBTC': 1000.0}

    class Fake:
        def __init__(self, outer):
            self.outer = outer
            self.urls = []

        def list(self, prefix):
            return list(self.outer.LISTING.get(prefix, []))

        def fetch(self, url):
            self.urls.append(url)
            sym = url.rsplit('/', 1)[1].split('-')[0]
            if sym not in self.outer.VOLUME:
                return None
            row = ['1793491200000', '1', '1', '1', '1', '1', '1793577599999', repr(self.outer.VOLUME[sym]),
                   '1', '1', '1', '0']
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w') as z:
                z.writestr(url.rsplit('/', 1)[1].replace('.zip', '.csv'), ','.join(row) + '\n')
            return buf.getvalue()

    def test_usdt_pairs_with_a_perpetual_ranked_by_quote_volume(self):
        fake = self.Fake(self)
        c = self.cache(archive=fake)
        self.assertEqual(c.universe(2), ['BBBUSDT', 'CCCUSDT'])
        self.assertEqual(c.universe(10), ['BBBUSDT', 'CCCUSDT', 'AAAUSDT'])   # OLDUSDT has no recent month
        self.assertTrue(all('/spot/monthly/klines/' in u and '-1d-2026-11.zip' in u for u in fake.urls))
        self.assertEqual(len(fake.urls), 4)                                  # ranked once, then cached
        self.assertEqual(self.cache(archive=Offline()).universe(1), ['BBBUSDT'])

    def test_early_in_a_month_the_month_before_is_ranked(self):
        self.clock.now = dt.datetime(2026, 12, 3, tzinfo=UTC)
        fake = self.Fake(self)
        self.cache(archive=fake).universe(1)
        self.assertIn('-1d-2026-10.zip', fake.urls[0])

    def test_fixture_universe(self):
        self.assertEqual(self.cache().universe(5), ['BTCUSDT', 'ETHUSDT'])


class Http(unittest.TestCase):
    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.close()

    def test_fetch_maps_404_to_none_and_raises_otherwise(self):
        import urllib.error

        def urlopen(req, timeout):
            url = req.full_url if hasattr(req, 'full_url') else req
            if url.endswith('missing.zip'):
                raise urllib.error.HTTPError(url, 404, 'Not Found', {}, None)
            if url.endswith('broken.zip'):
                raise urllib.error.HTTPError(url, 500, 'Server Error', {}, None)
            return self.Response(b'zipbytes')

        a = D.HttpArchive(urlopen=urlopen)
        self.assertEqual(a.fetch(D.BASE_URL + '/x/ok.zip'), b'zipbytes')
        self.assertIsNone(a.fetch(D.BASE_URL + '/x/missing.zip'))
        with self.assertRaises(D.ArchiveError):
            a.fetch(D.BASE_URL + '/x/broken.zip')

    def test_only_the_archive_host_is_fetched(self):
        a = D.HttpArchive(urlopen=lambda req, timeout: self.Response(b''))
        with self.assertRaises(ValueError):
            a.fetch('https://example.com/data/x.zip')

    def test_listing_follows_s3_pages(self):
        page1 = ('<?xml version="1.0" encoding="UTF-8"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                 '<IsTruncated>true</IsTruncated><NextMarker>data/futures/um/daily/klines/BTCUSDT/</NextMarker>'
                 '<CommonPrefixes><Prefix>data/futures/um/daily/klines/1000PEPEUSDT/</Prefix></CommonPrefixes>'
                 '<CommonPrefixes><Prefix>data/futures/um/daily/klines/BTCUSDT/</Prefix></CommonPrefixes>'
                 '</ListBucketResult>')
        page2 = ('<?xml version="1.0" encoding="UTF-8"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                 '<IsTruncated>false</IsTruncated>'
                 '<CommonPrefixes><Prefix>data/futures/um/daily/klines/ETHUSDT/</Prefix></CommonPrefixes>'
                 '</ListBucketResult>')
        seen = []

        def urlopen(req, timeout):
            url = req.full_url if hasattr(req, 'full_url') else req
            seen.append(url)
            return self.Response((page2 if 'marker=data' in url else page1).encode())

        names = D.HttpArchive(urlopen=urlopen).list('data/futures/um/daily/klines/')
        self.assertEqual(names, ['1000PEPEUSDT', 'BTCUSDT', 'ETHUSDT'])
        self.assertEqual(len(seen), 2)
        self.assertTrue(seen[0].startswith(D.LISTING_URL + '?delimiter=/&prefix=data/futures/um/daily/klines/'))


class FromSettings(unittest.TestCase):
    def test_fixtures_market_uses_the_fixture_archive(self):
        with tempfile.TemporaryDirectory() as d:
            s = config.Settings(data_dir=d, market='fixtures', cache_max_gb=0.5)
            c = D.SymbolCache.from_settings(s)
            self.addCleanup(c.close)
            self.assertIsInstance(c.archive, D.FixtureArchive)
            self.assertEqual(c.max_bytes, 500_000_000)
            self.assertEqual(c.directory, os.path.join(d, 'market'))
            s = config.Settings(data_dir=d)
            c2 = D.SymbolCache.from_settings(s)
            self.addCleanup(c2.close)
            self.assertIsInstance(c2.archive, D.HttpArchive)


if __name__ == '__main__':
    unittest.main()
