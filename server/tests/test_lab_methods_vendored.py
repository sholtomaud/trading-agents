"""The three vendored engines as lab plug-ins: on the recorded fixtures and the trial windows, given
the frozen candidates' parameters, they reproduce the golden forward runs exactly (the oracle
tests/test_golden.py uses)."""
import datetime as dt
import unittest

from tests import lab_fixtures as F
from trading_agents.lab import methods
from trading_agents.lab.types import Costs, Window


def trial_window(cand):
    return Window('forward', dt.date.fromisoformat(cand['trial_start']), F.cutoff() + dt.timedelta(days=1))


class Golden(unittest.TestCase):
    def check(self, ev, gold):
        self.assertEqual(ev.equity, gold['equity'])
        self.assertEqual(ev.trades, gold['trades'])
        self.assertEqual(ev.benchmark['equity'], gold['benchmark']['equity'])

    def test_velez_gate_hourly_5x(self):
        cand = F.candidate('hourly_5x')
        m = methods.get('velez_gate', universe=('BTCUSDT', 'ETHUSDT'))
        params = dict(symbol='BTCUSDT', cross='ETHUSDT', features=cand['features'], lev=cand['lev'], genome=cand['genome'])
        m.check(params)
        ev = m.evaluate(params, F.recorded(), trial_window(cand),
                        Costs(fee=cand['fee'], slippage=cand['slip'], funding=False))
        self.check(ev, F.golden('hourly_5x'))
        self.assertEqual(ev.metrics['trades'], len(ev.trades))

    def test_velez_gate_with_funding_charges_open_positions(self):
        cand = F.candidate('hourly_5x')
        m = methods.get('velez_gate', universe=('BTCUSDT', 'ETHUSDT'))
        params = dict(symbol='BTCUSDT', cross='ETHUSDT', features=cand['features'], lev=cand['lev'], genome=cand['genome'])
        w = Window('validation', dt.date(2026, 9, 1), dt.date(2026, 12, 1))
        off = m.evaluate(params, F.recorded(), w, Costs(fee=cand['fee'], slippage=cand['slip'], funding=False))
        on = m.evaluate(params, F.recorded(), w, Costs(fee=cand['fee'], slippage=cand['slip'], funding=True))
        self.assertGreater(len(on.trades), 0)
        paid = sum(t['funding'] for t in on.trades)
        self.assertNotEqual(paid, 0.0)
        self.assertAlmostEqual(off.equity[-1][1] - on.equity[-1][1], paid, delta=0.02 * len(on.equity))
        self.assertEqual([t['pnl'] for t in on.trades], [t['pnl'] for t in off.trades])

    def test_trend_1d(self):
        cand = F.candidate('trend_1d')
        m = methods.get('trend')
        params = dict(symbol='BTCUSDT', genome=cand['genome'])
        m.check(params)
        ev = m.evaluate(params, F.recorded(), trial_window(cand), Costs(fee=0.001, slippage=0.0005, funding=False))
        self.check(ev, F.golden('trend_1d'))

    def test_carry_btc_eth(self):
        cand = F.candidate('carry_btc_eth')
        m = methods.get('carry', universe=('BTCUSDT', 'ETHUSDT'))
        params = dict(coins=cand['coins'], notional_per_coin=cand['notional_per_coin'])
        m.check(params)
        ev = m.evaluate(params, F.recorded_carry(), trial_window(cand), Costs())
        gold = F.golden('carry_btc_eth')
        self.check(ev, gold)
        self.assertIsNotNone(ev.metrics['buy_and_hold_return'])

    def test_carry_doubled_costs_cost_more(self):
        cand = F.candidate('carry_btc_eth')
        m = methods.get('carry', universe=('BTCUSDT', 'ETHUSDT'))
        params = dict(coins=cand['coins'], notional_per_coin=cand['notional_per_coin'])
        one = m.evaluate(params, F.recorded_carry(), trial_window(cand), Costs())
        two = m.evaluate(params, F.recorded_carry(), trial_window(cand), Costs(scale=2.0))
        self.assertAlmostEqual(two.metrics['fees'], 2 * one.metrics['fees'])
        self.assertLess(two.equity[-1][1], one.equity[-1][1])
        # the vendored cost schedule is back in place afterwards
        again = m.evaluate(params, F.recorded_carry(), trial_window(cand), Costs())
        self.assertEqual(again.equity, one.equity)


if __name__ == '__main__':
    unittest.main()
