"""The live fund value uses the desk: trades made since the daily mark count (livefeed.py, live/desk.py)."""
import datetime as dt
import shutil
import tempfile
import unittest

from trading_agents import config, livefeed as L
from trading_agents.app import create_app
from trading_agents.source import RunDirSource

from tests.helpers import GOLDEN
from tests.test_live_desk import FAST, MARKET, Base, row
from tests.test_live_engines import ms
from tests.test_livefeed import basis, held

MARK_END = dt.datetime(2026, 12, 16, tzinfo=dt.timezone.utc)


def leg(side='long', market='perp', notional=5000.0, ref=50000.0, spot=49900.0):
    return dict(symbol='BTCUSDT', market=market, side=side, notional=notional, ref_price=ref, spot_ref_price=spot)


class FakeDesk:
    def __init__(self, views):
        self.views = views

    def holding(self, sid):
        return self.views.get(sid)


class Fund(unittest.TestCase):
    def basis(self, views):
        d = tempfile.mkdtemp(prefix='ta-desk-fund-')
        self.addCleanup(shutil.rmtree, d, True)
        app = create_app(config.Settings(runs_dir=GOLDEN, data_dir=d), RunDirSource(GOLDEN))
        app.state.ctx.desk = FakeDesk(views)
        return {s.id: s for s in L.build_basis(app.state.ctx).strategies}

    def test_what_it_holds_now_replaces_what_it_held_at_the_mark(self):
        s = self.basis({'hourly_5x': (MARK_END + dt.timedelta(hours=5), 9500.0, [leg()])})['hourly_5x']
        self.assertEqual(s.positions, [L.Pos('BTCUSDT', 'long', 5000 / 49900.0, 49900.0)])
        self.assertAlmostEqual(s.offset, 9500.0 - s.mark_equity)
        self.assertFalse(s.hedged)

    def test_a_desk_behind_the_mark_is_not_used(self):
        self.assertEqual(self.basis({'hourly_5x': (MARK_END - dt.timedelta(hours=1), 9500.0, [leg()])})['hourly_5x'].positions, [])

    def test_both_sides_is_hedged_and_spot_missing_falls_back_to_the_legs_own_price(self):
        s = self.basis({'trend_1d': (MARK_END, 10000.0, [leg(market='spot', spot=None), leg('short')])})['trend_1d']
        self.assertTrue(s.hedged)
        self.assertEqual(s.positions[0].ref_price, 50000.0)

    def test_a_trade_closed_since_the_mark_counts_though_nothing_is_held(self):
        f = L.mark(basis(held(dollars=5000.0, offset=-200.0)), {})
        self.assertAlmostEqual(f['pnl'], -100.0)
        self.assertEqual((f['open'], f['flat']), (0, 1))


class PerpLegs(Base):
    async def test_a_perp_leg_knows_where_spot_stood(self):
        d = self.make([row('fast', FAST)])
        await d.tick()
        for _ in range(100):
            if d.positions('fast'):
                break
            self.now += 3_600_000
            await d.tick()
        x = d.positions('fast')[0]
        spot = MARKET.bars('BTCUSDT', '1h', 'spot').data
        self.assertEqual(x['spot_ref_price'], spot[spot[:, 0] == ms(x['as_of'][:-1]) - 3_600_000][0, 4])


del Base    # its own tests run in test_live_desk


if __name__ == '__main__':
    unittest.main()
