"""Why a strategy holds nothing, and a gain since the mark that is only the gain since the mark
(live/engines.py, live/desk.py, livefeed.py)."""
import datetime as dt
import shutil
import tempfile
import unittest

from trading_agents import config, livefeed as L
from trading_agents.app import create_app
from trading_agents.live.engines import decider
from trading_agents.models import LiveFund
from trading_agents.source import RunDirSource

from tests.helpers import GOLDEN
from tests.test_live_desk import FAST, MARKET, Base, row
from tests.test_live_engines import BREAKOUT, book_of, lab_row, ms
from tests.test_livefeed import basis, held

MARK_END = dt.datetime(2026, 12, 16, tzinfo=dt.timezone.utc)
UTC = dt.timezone.utc


class WaitingFor(unittest.TestCase):
    def test_a_flat_breakout_names_the_closes_that_would_open_a_trade(self):
        d = decider(lab_row('breakout', BREAKOUT, start=dt.date(2024, 2, 1)))
        book, funding = book_of(MARKET)
        key = d.needs.bars[0]
        seen = 0
        at = ms('2024-02-05')
        for _ in range(60):
            v = d.decide(book, funding, at)
            if v.waiting is None and not v.legs:
                bars = book.array(key, d.due(at))[-BREAKOUT['entry_n']:]
                self.assertIn(f'above ${bars[:, 2].max():,.2f}', v.waiting_for)
                seen += 1
            elif v.legs:
                self.assertIsNone(v.waiting_for)
            at += 4 * 3_600_000
        self.assertGreater(seen, 0)


class SinceTheMark(Base):
    async def test_the_desk_knows_its_equity_at_each_midnight(self):
        d = self.make([row('fast', FAST)])
        await d.tick()                                        # started at 00:30
        end = dt.datetime(2024, 2, 10, tzinfo=UTC)
        first = d.equity_on('fast', end)
        self.assertEqual(first, d.equity('fast'))              # decided at 00:00
        await self.to('2024-02-10T09:30:00')
        self.assertEqual(d.equity_on('fast', end), first)      # and it stays what it was
        self.assertIsNotNone(d.equity_on('fast', end - dt.timedelta(days=1)))
        self.assertIsNone(d.equity_on('fast', end - dt.timedelta(days=30)))

    async def test_a_flat_strategy_says_what_it_waits_for(self):
        d = self.make([row('fast', FAST)])
        await d.tick()
        for _ in range(200):
            s = d.state('fast')
            if s['status'] == 'flat':
                break
            self.now += 3_600_000
            await d.tick()
        self.assertEqual(s['status'], 'flat')
        self.assertIn('above $', s['waiting_for'])


class FakeDesk:
    def __init__(self, holding, at_mark, trades=()):
        self._holding, self._at_mark, self._trades = holding, at_mark, list(trades)

    def holding(self, sid):
        return self._holding if sid == 'hourly_5x' else None

    def equity_on(self, sid, end):
        return self._at_mark if end == MARK_END else None

    def trades(self, sid, limit=50):
        return self._trades

    def state(self, sid):
        return dict(waiting_for='a signal', next_decision_at=MARK_END + dt.timedelta(hours=6))


class Basis(unittest.TestCase):
    def strategy(self, desk):
        d = tempfile.mkdtemp(prefix='ta-waiting-')
        self.addCleanup(shutil.rmtree, d, True)
        app = create_app(config.Settings(runs_dir=GOLDEN, data_dir=d), RunDirSource(GOLDEN))
        app.state.ctx.desk = desk
        return next(s for s in L.build_basis(app.state.ctx).strategies if s.id == 'hourly_5x')

    def test_a_desk_that_disagrees_with_the_mark_shows_no_gain_until_something_happens(self):
        s = self.strategy(FakeDesk((MARK_END + dt.timedelta(hours=5), 9500.0, []), 9500.0))
        self.assertAlmostEqual(s.offset, 0.0)

    def test_a_trade_since_the_mark_counts_from_the_desks_own_equity_at_the_mark(self):
        done = dict(entry_at=(MARK_END + dt.timedelta(hours=1)).isoformat(),
                    exit_at=(MARK_END + dt.timedelta(hours=3)).isoformat())
        old = dict(entry_at='2026-12-10T00:00:00+00:00', exit_at='2026-12-11T00:00:00+00:00')
        s = self.strategy(FakeDesk((MARK_END + dt.timedelta(hours=5), 9440.0, []), 9500.0, [done, old]))
        self.assertAlmostEqual(s.offset, -60.0)
        self.assertEqual((s.trades, s.waiting_for), (1, 'a signal'))


class Marked(unittest.TestCase):
    def test_strategies_holding_nothing_are_listed_with_what_they_made_and_wait_for(self):
        at = MARK_END + dt.timedelta(hours=6)
        f = L.mark(basis(held('a', dollars=0.0), held('b', dollars=5000.0, offset=-200.0, trades=2, waiting_for='x',
                                                      next_decision_at=at)), {})
        LiveFund.model_validate(f)
        self.assertEqual([r['id'] for r in f['idle']], ['b', 'a'])
        b = f['idle'][0]
        self.assertAlmostEqual(b['fund_pnl'], -100.0)
        self.assertEqual((b['trades'], b['waiting_for'], b['next_decision_at']), (2, 'x', at))
        self.assertEqual(f['trades'], 2)


del Base    # its own tests run in test_live_desk


if __name__ == '__main__':
    unittest.main()
