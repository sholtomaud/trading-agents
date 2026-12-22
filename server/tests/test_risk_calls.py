"""The traders' own risk decisions: hold, hedge or cut at each close (risk_calls.py, fund.py).

Synthetic curves exercise the mechanics only; nothing computed on them is a return (AGENTS.md)."""
import datetime as dt
import math
import unittest

from trading_agents import fund as B
from trading_agents import risk_calls as RC
from trading_agents.ceo.directives import Policy

from tests.test_fund_book import FS, day, rec, wobble

UTC = dt.timezone.utc
RISE = [0.004 + 0.002 * math.sin(0.9 * i) for i in range(10)]


def settings(**kw):
    return RC.RiskCalls(**{**dict(since=day(0), drawdown=0.10, leverage=3.0), **kw})


def readings(**kw):
    base = dict(invested=1.0, own_fall=0.0, floor_fall=0.0, drawdown_limit=0.10, gross=1.0, net=1.0,
                leverage_limit=3.0, beta=1.0, r2=0.9, edge=0.05, recent=0.01, prev_hedge=0.0)
    return RC.Readings(**{**base, **kw})


class Decide(unittest.TestCase):
    def test_holds_while_less_than_half_the_limit_is_used(self):
        c = RC.decide(readings(own_fall=0.049))
        self.assertEqual((c.action, c.kept, c.hedge), ('hold', 1.0, 0.0))
        self.assertIn('4.9%', c.reason)

    def test_nothing_invested_is_a_hold_with_nothing_to_protect(self):
        c = RC.decide(readings(invested=0.0, own_fall=0.2))
        self.assertEqual((c.action, c.hedge), ('hold', 0.0))
        self.assertIn('cash', c.reason)

    def test_cuts_in_steps_when_the_strategies_only_follow_the_market(self):
        for fall, kept in ((0.05, 0.75), (0.075, 0.5)):
            c = RC.decide(readings(own_fall=fall, edge=-0.01))
            self.assertEqual((c.action, c.kept, c.hedge), ('cut', kept, 0.0))
            self.assertIn('not beaten', c.reason)

    def test_hedges_when_the_strategies_beat_the_market_they_move_with(self):
        c = RC.decide(readings(own_fall=0.05, beta=0.8))
        self.assertEqual((c.action, c.kept), ('hedge', 1.0))
        self.assertAlmostEqual(c.hedge, 0.25 * 0.8)
        self.assertIn('short', c.reason)

    def test_never_shorts_more_than_it_is_long(self):
        self.assertAlmostEqual(RC.decide(readings(own_fall=0.075, beta=3.0, net=0.4)).hedge, 0.4)

    def test_never_hedges_a_position_it_does_not_know_or_does_not_hold(self):
        for net in (None, 0.0, -0.5):
            c = RC.decide(readings(own_fall=0.06, net=net))
            self.assertEqual((c.action, c.hedge), ('cut', 0.0), net)

    def test_a_weak_link_to_the_market_is_cut_not_hedged(self):
        self.assertEqual(RC.decide(readings(own_fall=0.06, r2=0.3)).action, 'cut')
        self.assertEqual(RC.decide(readings(own_fall=0.06, beta=None, r2=None, edge=None)).action, 'cut')

    def test_past_the_limit_only_a_quarter_stays_and_only_while_it_earns(self):
        self.assertEqual(RC.decide(readings(own_fall=0.11)).kept, 0.25)
        c = RC.decide(readings(own_fall=0.11, recent=-0.01))
        self.assertEqual((c.action, c.kept, c.hedge), ('cut', 0.0, 0.0))

    def test_the_floors_fall_counts_as_the_traders_own(self):
        c = RC.decide(readings(floor_fall=0.08, edge=-1))
        self.assertEqual(c.kept, 0.5)
        self.assertIn('floor', c.reason)

    def test_leverage_over_the_limit_is_cut_to_it(self):
        c = RC.decide(readings(gross=4.0))
        self.assertEqual(c.action, 'cut')
        self.assertAlmostEqual(c.kept, 0.75)
        # A hedge is a position too: it cannot push the trader over its leverage limit.
        c = RC.decide(readings(own_fall=0.06, gross=2.95, net=2.9, beta=2.0))
        self.assertLessEqual(c.kept * 2.95 + c.hedge, 3.0 + 1e-9)

    def test_a_small_change_does_not_trade_the_hedge(self):
        self.assertAlmostEqual(RC.decide(readings(own_fall=0.05, beta=0.8, prev_hedge=0.22)).hedge, 0.22)


class InTheBook(unittest.TestCase):
    """One BTC strategy that rises, then falls with the market."""

    def records(self, falls=8, **kw):
        r = RISE + [-0.012] * falls
        bench = kw.pop('bench', r)
        x = rec('a', r, bench=bench, **kw)
        x.closes = {day(i): (1.0, 1.0) for i in range(len(r) + 1)}
        return [x]

    def book(self, rs, risk, policy=None):
        return B.build_book(rs, FS, 0.5, policy, risk=risk)

    def test_without_risk_calls_the_book_is_unchanged(self):
        a, b = self.book(self.records(), None), self.book(self.records(), settings(since=day(99)))
        self.assertEqual(a.fund_equity(), b.fund_equity())
        self.assertFalse(b.risk_calls('directional')['traders'])
        self.assertTrue(b.risk_calls('directional')['deciding'])
        self.assertFalse(a.risk_calls('directional')['deciding'])

    def test_no_result_before_the_first_decision_changes(self):
        plain, run = self.book(self.records(), None), self.book(self.records(), settings(since=day(14)))
        cut = [d for d, _ in plain.fund_equity()].index(day(14)) + 1
        self.assertEqual(plain.fund_equity()[:cut], run.fund_equity()[:cut])
        self.assertTrue(all(c['date'] >= day(14) for c in run.risk_calls('directional')['history']))

    def test_a_decision_uses_nothing_after_its_close(self):
        short, long = self.records(5), self.records(8)
        a = self.book(short, settings()).floors['directional'].traders
        b = self.book(long, settings()).floors['directional'].traders
        for x, y in zip(a, b):
            self.assertEqual(x['calls'], y['calls'][:len(x['calls'])])

    def test_traders_cut_as_the_fall_grows_and_lose_less(self):
        plain, run = self.book(self.records(), None), self.book(self.records(), settings())
        now = run.risk_calls('directional')['traders']
        self.assertEqual({c['action'] for c in now}, {'cut'} | {c['action'] for c in now if c['invested'] == 0})
        self.assertGreater(run.fund_equity()[-1][1], plain.fund_equity()[-1][1])
        fl = run.floors['directional']
        top = next(t for t in fl.traders if t['style'] == 'top1')
        self.assertLess(sum(top['weights'].values()), 1)
        self.assertIn('Risk:', top['rebalances'][-1][2])

    def test_a_cut_pays_costs(self):
        # Flat after the fall: the only change in value from here is what trading the cut costs.
        rs = self.records(6)
        rs[0].equity += [(day(17 + i), rs[0].equity[-1][1]) for i in range(1)]
        tr = next(t for t in self.book(rs, settings()).floors['directional'].traders if t['style'] == 'top1')
        kept = [c['kept'] for _, c in tr['calls']]
        i = next(k for k in range(1, len(kept)) if kept[k] < kept[k - 1])
        want = 1 + kept[i] * -0.012 - (kept[i - 1] - kept[i]) * RC.COST
        self.assertAlmostEqual(tr['units'][i + 1] / tr['units'][i], want, places=9)

    def test_a_hedge_earns_the_opposite_of_btc_less_costs_and_funding(self):
        market = [0.001 + 0.004 * math.sin(0.9 * i) for i in range(10)] + [-0.02] * 7
        own = [x + (0.004 if i < 10 else 0.006) for i, x in enumerate(market)]
        run = self.book(self.records_of(own, market), settings())
        tr = next(t for t in run.floors['directional'].traders if t['style'] == 'top1')
        i = next(k for k, (_, c) in enumerate(tr['calls']) if c['action'] == 'hedge')
        c = tr['calls'][i][1]
        self.assertGreater(c['hedge'], 0)
        want = 1 + own[i] - c['hedge'] * market[i] - c['hedge'] * (RC.COST + RC.FUNDING)
        self.assertAlmostEqual(tr['units'][i + 1] / tr['units'][i], want, places=9)
        self.assertTrue(any(h['kind'] == 'risk_call' and 'short' in h['message'] for h in run.happenings()))

    def records_of(self, own, market):
        x = rec('a', own, bench=market, )
        x.closes = {day(i): (1.0, 1.0) for i in range(len(own) + 1)}
        return [x]

    def test_the_floor_risk_counts_the_hedge(self):
        market = [0.001 + 0.004 * math.sin(0.9 * i) for i in range(10)] + [-0.02] * 4
        own = [x + (0.004 if i < 10 else 0.006) for i, x in enumerate(market)]
        rs = self.records_of(own, market)
        rs[0].positions = [dict(symbol='BTCUSDT', market='spot', side='long', value=rs[0].equity[-1][1],
                                entry_time='2026-01-10T00:00:00Z', entry_price=None, mark_price=None)]
        run = self.book(rs, settings())
        calls = run.risk_calls('directional')['traders']
        usd = sum(c['hedge_usd'] for c in calls)
        self.assertGreater(usd, 0)
        r = run.floor_risk('directional', dict(leverage=3, floor_drawdown=.1, strategy_drawdown=.2))
        self.assertEqual(r['stance'], 'partly_hedged')
        self.assertAlmostEqual(sum(p['value'] for p in r['positions'] if p['side'] == 'short'), usd)
        self.assertAlmostEqual(r['net'], sum(p['value'] * (1 if p['side'] == 'long' else -1) for p in r['positions']))
        self.assertTrue(all(x['enforced'] for x in r['limits']))
        self.assertIn('traders', r['hedging'])

    def test_a_directive_tightens_the_traders_limit_from_its_next_close(self):
        d = dict(id=7, type='max_drawdown', scope_kind='floor', scope_id='directional', params={'limit': 0.06},
                 issued_at=dt.datetime.combine(day(13), dt.time(), UTC), revoked_at=None, expires_at=None)
        run = self.book(self.records(), settings(drawdown=0.5), Policy([d]))
        calls = next(t for t in run.floors['directional'].traders if t['style'] == 'top1')['calls']
        lims = {when: c['drawdown_limit'] for when, c in calls}
        self.assertEqual((lims[day(11)], lims[day(12)]), (0.5, 0.06))
        self.assertTrue(any(c['action'] == 'cut' for _, c in calls))

    def test_a_trader_leverage_directive_binds_that_trader(self):
        d = dict(id=8, type='max_gross_leverage', scope_kind='trader', scope_id='directional-top1',
                 params={'limit': 0.5}, issued_at=dt.datetime(2025, 1, 1, tzinfo=UTC), revoked_at=None, expires_at=None)
        run = self.book([self.records(0)[0]], settings(), Policy([d]))
        kept = {c['trader_id']: c['kept'] for c in run.risk_calls('directional')['traders']}
        self.assertAlmostEqual(kept['directional-top1'], 0.5)
        self.assertEqual(kept['directional-top3'], 1.0)


if __name__ == '__main__':
    unittest.main()
