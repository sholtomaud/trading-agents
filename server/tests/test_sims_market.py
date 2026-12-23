"""Synthetic markets (sims/market.py): recorded days in a new order, with noise, and nothing shared between
the days agents train on and the days the fund trades. Mechanics only."""
import datetime as dt
import unittest

import numpy as np

from tests.sim_fixtures import FIRST, history, plan
from trading_agents.lab.types import Funding
from trading_agents.sims.market import DAY_MS, HOUR_MS, World, build_history, day_ms

START = dt.date(2027, 1, 1)


def world(seed=1, **kw):
    return World(history(), plan(**kw), seed, START)


class Sampling(unittest.TestCase):
    def test_the_fund_never_trades_a_day_its_agents_could_have_trained_on(self):
        for seed in range(20):
            w = world(seed)
            before, traded = set(w.source[:w.pre].tolist()), set(w.source[w.pre:].tolist())
            self.assertEqual(len(w.source), w.pre + 40)
            self.assertFalse(before & traded)

    def test_the_same_seed_gives_the_same_market_and_another_seed_another(self):
        a, b, c = world(3), world(3), world(4)
        x, y, z = (w.bars('BTCUSDT', '1h', 'spot', w.first, w.end).data for w in (a, b, c))
        np.testing.assert_array_equal(x, y)
        self.assertFalse(np.allclose(x[:, 4], z[:, 4]))

    def test_without_randomness_a_block_repeats_the_recorded_returns(self):
        w, h = world(2, randomness=0.0), history()
        got = np.diff(np.log(w.bars('ETHUSDT', '1h', 'spot', w.first, w.end).data[:, 4]))
        real = np.diff(np.log(h.bars['ETHUSDT', 'spot'][:, 4]))
        for d in (1, 50, len(w.source) - 1):
            s = w.source[d]
            np.testing.assert_allclose(got[d * 24 - 1:d * 24 + 23], real[s * 24 - 1:s * 24 + 23], atol=1e-9)

    def test_coins_keep_moving_together(self):
        w = world(2, randomness=0.0)
        s, h = w.source[7], history()
        for sym in h.symbols:
            day = w.bars(sym, '1d', 'spot', w.first, w.end).data[7]
            rec = h.bars[sym, 'spot'][s * 24:(s + 1) * 24]
            self.assertAlmostEqual(day[4] / day[1], rec[-1, 4] / rec[0, 1], places=9)


class Prices(unittest.TestCase):
    def test_bars_are_well_formed_at_every_interval(self):
        w = world(1, randomness=1.0)
        for interval, step in (('1h', HOUR_MS), ('4h', 4 * HOUR_MS), ('1d', DAY_MS)):
            b = w.bars('BTCUSDT', interval, 'perp', w.first, w.end).data
            self.assertTrue(np.all(np.diff(b[:, 0]) == step))
            self.assertEqual(len(b), len(w.source) * DAY_MS // step)
            self.assertTrue(np.all(b[:, 2] >= b[:, [1, 3, 4]].max(axis=1)))
            self.assertTrue(np.all(b[:, 3] <= b[:, [1, 2, 4]].min(axis=1)))
            self.assertTrue(np.all(b[:, 3] > 0))

    def test_trading_starts_at_the_last_recorded_price(self):
        w = world(6)
        b = w.bars('SOLUSDT', '1d', 'spot', START - dt.timedelta(days=1), START).data
        self.assertAlmostEqual(b[-1, 4], history().bars['SOLUSDT', 'spot'][-1, 4], places=6)

    def test_the_perpetual_keeps_its_premium_over_spot(self):
        w = world(1, randomness=0.5)
        spot, perp = (w.bars('BTCUSDT', '1h', m, w.first, w.end).data[:, 4] for m in ('spot', 'perp'))
        self.assertLess(np.abs(perp / spot - 1.0005).max(), 5e-4)

    def test_funding_prints_move_with_their_day(self):
        w = world(1)
        f = w.funding('BTCUSDT', START, w.end)
        self.assertIsInstance(f, Funding)
        self.assertEqual(len(f.data), 40 * 3)
        self.assertEqual(f.data[0, 0], day_ms(START))

    def test_asking_for_a_range_cuts_it(self):
        w = world(1)
        b = w.bars('BTCUSDT', '1h', 'spot', START, START + dt.timedelta(days=2)).data
        self.assertEqual((len(b), b[0, 0]), (48, day_ms(START)))


class Recorded(unittest.TestCase):
    def test_gaps_are_filled_with_the_last_price_and_no_volume(self):
        full = history()

        def bars(sym, interval, market, a, b):
            x = full.bars[sym, market]
            x = np.delete(x, slice(30, 33), axis=0)
            return type('B', (), {'data': x})
        h = build_history(bars, lambda s, a, b: Funding(s, full.funding[s]), ('BTCUSDT',), FIRST,
                          FIRST + dt.timedelta(days=260))
        x = h.bars['BTCUSDT', 'spot']
        self.assertEqual(len(x), 260 * 24)
        self.assertTrue(np.all(x[30:33, 1:5] == x[29, 4]))
        self.assertTrue(np.all(x[30:33, 5] == 0))

    def test_it_ends_where_the_first_series_ends(self):
        full = history()
        cut = full.funding['BTCUSDT'][:200 * 3]
        h = build_history(lambda s, i, m, a, b: type('B', (), {'data': full.bars[s, m]}),
                          lambda s, a, b: Funding(s, cut), ('BTCUSDT',), FIRST, FIRST + dt.timedelta(days=260))
        self.assertEqual(h.days, 200)

    def test_a_missing_series_is_an_error_not_an_invention(self):
        full = history()
        with self.assertRaisesRegex(ValueError, 'BTCUSDT'):
            build_history(lambda s, i, m, a, b: type('B', (), {'data': np.zeros((0, 7))}),
                          lambda s, a, b: Funding(s, full.funding[s]), ('BTCUSDT',), FIRST, FIRST + dt.timedelta(days=9))

    def test_it_survives_a_file(self):
        import os
        import tempfile
        from trading_agents.sims.market import History
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'h.npz')
            history().save(p)
            h = History.load(p)
        self.assertEqual((h.symbols, h.first, h.days), (history().symbols, FIRST, 260))
        np.testing.assert_array_equal(h.bars['ETHUSDT', 'perp'], history().bars['ETHUSDT', 'perp'])


if __name__ == '__main__':
    unittest.main()
