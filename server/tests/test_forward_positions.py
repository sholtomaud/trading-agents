"""What a replayed strategy still holds at its last mark: what /ws/live prices (lab/forward.py, pool.py)."""
import datetime as dt
import shutil
import sqlite3
import tempfile
import unittest

import numpy as np

from trading_agents.lab import forward, work
from trading_agents.lab.methods.base import Evaluation, MarketData
from trading_agents.lab.types import Bars, Window
from trading_agents.pool import PoolStore

from tests.lab_fixtures import candidate
from tests.test_forward import data

DAY = 86_400_000
T0 = int(dt.datetime(2026, 12, 14, tzinfo=dt.timezone.utc).timestamp() * 1000)
NOW = dt.datetime(2026, 12, 16, 12, tzinfo=dt.timezone.utc)


def bars(symbol, interval, market, closes, step):
    return Bars(symbol, interval, market, np.array([[T0 + i * step, c, c, c, c, 1.0, 1.0] for i, c in enumerate(closes)]))


def evaluation(family, trades, equity=11000.0):
    w = Window('forward', dt.date(2026, 12, 14), dt.date(2026, 12, 16))
    return Evaluation(family, {'symbol': 'DOGEUSDT'}, w, [['2026-12-14', 10000.0], ['2026-12-15', equity]], trades, {})


def trade(**kw):
    return dict(dict(entry_time='2026-12-15T00:00:00Z', exit_time=None, side='short', entry_price=0.2, notional=2000.0), **kw)


SPOT = bars('DOGEUSDT', '1d', 'spot', [0.19, 0.25], DAY)


class Open(unittest.TestCase):
    def test_a_perp_position_is_its_value_at_the_mark_in_spot_units(self):
        perp = bars('DOGEUSDT', '1h', 'perp', [0.2] * 47 + [0.24], 3_600_000)
        out = forward.open_positions('breakout', evaluation('breakout', [trade()]), MarketData([perp]), SPOT)
        # $2,000 shorted at 0.20 is worth $2,400 at the perp's last 0.24; spot closed at 0.25.
        self.assertEqual(out[0]['symbol'], 'DOGEUSDT')
        self.assertEqual((out[0]['side'], out[0]['ref_price']), ('short', 0.25))
        self.assertAlmostEqual(out[0]['units'], 2400 / 0.25)
        self.assertAlmostEqual(out[0]['value'], 2400)
        self.assertEqual((out[0]['market'], out[0]['entry_price'], out[0]['mark_price'], out[0]['entry_time']),
                         ('perp', 0.2, 0.24, '2026-12-15T00:00:00Z'))

    def test_velez_gate_uses_the_bar_it_filled_on_not_the_rounded_price(self):
        spot = bars('DOGEUSDT', '1h', 'spot', [0.134] * 47 + [0.2], 3_600_000)
        t = trade(side='long', entry_price=0.13)          # the engine rounds to cents
        out = forward.open_positions('velez_gate', evaluation('velez_gate', [t]), MarketData([spot]), SPOT)
        self.assertAlmostEqual(out[0]['units'], 2000 / 0.134 * 0.2 / 0.25)

    def test_trend_holds_its_share_of_the_marked_equity(self):
        spot = bars('DOGEUSDT', '1d', 'spot', [0.19, 0.25], DAY)
        out = forward.open_positions('trend', evaluation('trend', [trade(side='long', exposure_after=0.5)]),
                                     MarketData([spot]), SPOT)
        self.assertAlmostEqual(out[0]['units'], 0.5 * 11000 / 0.25)
        self.assertEqual(forward.open_positions('trend', evaluation('trend', [trade(exposure_after=0.0)]),
                                                MarketData([spot]), SPOT), [])

    def test_carry_is_a_long_and_a_short_of_each_coin(self):
        ev = evaluation('carry', [dict(entry_time='2026-12-14T23:59:00Z', exit_time=None, side='long spot / short perp',
                                       entry_price=0.2, notional=1000.0)])
        ev.params = {'coins': ['DOGE'], 'notional_per_coin': 0.1}
        md = MarketData([SPOT, bars('DOGEUSDT', '1d', 'perp', [0.19, 0.26], DAY)])
        out = forward.open_positions('carry', ev, md, None)
        self.assertEqual([(p['symbol'], p['market'], p['side'], p['units'], p['mark_price'], p['ref_price']) for p in out],
                         [('DOGEUSDT', 'spot', 'long', 5000.0, 0.25, 0.25),
                          ('DOGEUSDT', 'perp', 'short', 5000.0, 0.26, 0.25)])

    def test_closed_is_flat_and_no_spot_price_is_unknown(self):
        perp = bars('DOGEUSDT', '1h', 'perp', [0.2] * 48, 3_600_000)
        md = MarketData([perp])
        done = evaluation('breakout', [trade(exit_time='2026-12-15T09:00:00Z')])
        self.assertEqual(forward.open_positions('breakout', done, md, SPOT), [])
        self.assertIsNone(forward.open_positions('breakout', evaluation('breakout', [trade()]), md, None))
        stale = bars('DOGEUSDT', '1d', 'spot', [0.19], DAY)       # spot stops a day before the mark
        self.assertIsNone(forward.open_positions('breakout', evaluation('breakout', [trade()]), md, stale))


class Replayed(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='ta-positions-')
        self.addCleanup(shutil.rmtree, self.root, True)
        work.clear_cache()
        self.addCleanup(work.clear_cache)

    def test_replay_reports_positions_on_recorded_data(self):
        p = dict(symbol='BTCUSDT', genome=candidate('trend_1d')['genome'])
        out = forward.replay('trend', ['BTCUSDT'], p, '2026-12-02', '2026-12-16', data(self.root))
        self.assertIsInstance(out['positions'], list)

    def test_positions_are_stored_and_an_older_file_is_replayed_again(self):
        path = self.root + '/fund.sqlite3'
        db = sqlite3.connect(path)
        db.execute('CREATE TABLE forward (strategy_id TEXT PRIMARY KEY, end_day TEXT NOT NULL, equity TEXT NOT NULL,'
                   ' benchmark TEXT, trades INTEGER NOT NULL, note TEXT, updated_at TEXT NOT NULL)')
        db.execute("INSERT INTO forward VALUES ('old', '2026-12-16', '[]', NULL, 0, NULL, '2026-12-16T01:00:00+00:00')")
        db.commit()
        db.close()
        store = PoolStore(path)
        self.addCleanup(store.close)
        self.assertFalse(store.forward('old')['has_positions'])
        pos = [dict(symbol='BTCUSDT', side='long', units=1.0, ref_price=2.0)]
        store.set_forward('new', dt.date(2026, 12, 16), {'equity': [], 'positions': pos}, NOW)
        self.assertEqual((store.forward('new')['positions'], store.forward('new')['has_positions']), (pos, True))
        store.set_forward('odd', dt.date(2026, 12, 16), {'error': 'x'}, NOW)
        self.assertEqual((store.forward('odd')['positions'], store.forward('odd')['has_positions']), (None, True))


if __name__ == '__main__':
    unittest.main()
