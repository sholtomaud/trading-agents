"""The traders' risk decisions in the service: when they begin, what is kept, and what the API and /ws/live say."""
import datetime as dt
import unittest

from fastapi.testclient import TestClient

from trading_agents import config, livefeed as L
from trading_agents import risk_calls as RC
from trading_agents.models import FloorRiskCalls

from tests.test_fund_api import Base
from tests.test_livefeed import basis, held

FUND = config.FundSettings(min_days=3)


class Service(Base):
    def test_decisions_begin_at_the_next_close_and_change_no_result(self):
        app = self.app(fund=FUND)
        svc = app.state.ctx.fund
        book = svc.book()
        self.assertEqual(svc.store.meta('risk_calls_from'), svc.clock().date().isoformat())
        self.assertTrue(all(not tr['calls'] for fl in book.floors.values() for tr in fl.traders))
        body = TestClient(app).get('/api/floors/directional/risk-calls').json()
        d = FloorRiskCalls.model_validate(body)
        self.assertEqual((d.deciding, d.traders, d.history), (True, [], []))
        self.assertIn('first risk decisions', d.summary)
        self.assertEqual(TestClient(app).get('/api/floors/nope/risk-calls').status_code, 404)

    def test_the_start_is_kept(self):
        svc = self.app(fund=FUND).state.ctx.fund
        svc.store.set_meta('risk_calls_from', '2026-12-10')
        book = svc.book()
        self.assertEqual(book.risk.since, dt.date(2026, 12, 10))
        calls = [c for fl in book.floors.values() for tr in fl.traders for c in tr['calls']]
        self.assertTrue(calls)
        self.assertGreaterEqual(min(d for d, _ in calls), dt.date(2026, 12, 10))
        for fid in ('directional', 'market_neutral'):
            FloorRiskCalls.model_validate(svc.risk_calls(fid))

    def test_what_a_strategy_held_at_a_close_is_kept_as_first_seen(self):
        svc = self.app(fund=FUND).state.ctx.fund
        svc.sync()
        last = {r.id: r for r in svc._records()}
        carry = next(r for r in last.values() if r.family == 'carry')
        day = carry.equity[-1][0]
        gross, net = carry.closes[day]
        self.assertGreater(gross, 1)
        self.assertAlmostEqual(net, 0, places=6)
        svc.store.add_holding(carry.id, day, 9.0, 9.0)
        self.assertEqual(svc.store.holdings()[carry.id][day], (gross, net))

    def test_btcs_close_is_read_only_while_there_is_a_hedge(self):
        svc = self.app(fund=FUND, market='fixtures').state.ctx.fund
        svc.sync_btc_close()
        self.assertIsNone(svc._btc_close())
        svc.book().hedge_usd = lambda fid: 500.0 if fid == 'directional' else 0.0
        svc.sync_btc_close()
        self.assertEqual(svc._btc_close()[0], dt.date(2026, 12, 15))
        self.assertGreater(svc._btc_close()[1], 1000)
        self.assertEqual(svc.book().btc_close, svc._btc_close())     # the book is built again with it


class Live(unittest.TestCase):
    def test_a_hedge_gains_when_btc_falls(self):
        b = basis(held(positions=[L.Pos('SOLUSDT', 'long', 10.0, 100.0)]))
        b.hedges = [('directional', L.Pos('BTCUSDT', 'short', 0.01, 50000.0))]
        f = L.mark(b, {'SOLUSDT': 100.0, 'BTCUSDT': 49000.0})
        self.assertAlmostEqual(f['pnl'], 10.0)
        self.assertIsNone(L.mark(b, {'SOLUSDT': 100.0})['pnl'])      # no BTC price: left out, never guessed


if __name__ == '__main__':
    unittest.main()
