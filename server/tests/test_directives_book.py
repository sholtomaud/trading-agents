"""Directives enforced by the book (fund.py): traders and supervisors obey them from the next close and
never backwards (docs/ceo-plan.md, work package 20).

Synthetic equity curves exercise the mechanics only; nothing computed on them is a return (AGENTS.md).
"""
import datetime as dt
import unittest

from trading_agents import fund as B
from trading_agents.ceo import directives as D
from trading_agents.models import Trader

from tests.test_fund_book import FS, day, rec, wobble

UTC = dt.timezone.utc


def at(i, hour=12):
    """A moment during fund day i (after the close of day i - 1, before the close of day i)."""
    return dt.datetime.combine(day(i), dt.time(hour), UTC)


def directive(id_, type_, params, issued, scope_kind='fund', scope_id=None, revoked=None):
    return dict(id=id_, type=type_, scope_kind=scope_kind, scope_id=scope_id, params=params, issued_at=issued,
                revoked_at=revoked, expires_at=None)


def records():
    return [rec('a', wobble(30, 0.010), family='trend'), rec('b', wobble(30, 0.006, phase=1), family='breakout'),
            rec('c', wobble(30, 0.004, phase=2), family='trend', symbols=['DOGEUSDT']),
            rec('n', wobble(30, 0.002), floor='market_neutral', family='carry')]


def everything(book):
    out = {}
    for tid in [t for f in B.FLOORS for t in book.trader_ids(f)]:
        t = book.trader(tid)
        out[tid] = (t['equity'], [(r['date'], [(h['strategy_id'], h['weight']) for h in r['holdings']], r['reason'])
                                  for r in t['rebalances']])
    out['fund'] = book.fund_equity()
    out['status'] = {s['id']: book.status_history(s['id']) for s in book.strategies()}
    return out


def upto(state, last):
    """Only what was decided at closes up to and including day `last`."""
    out = {}
    for k, v in state.items():
        if k == 'fund':
            out[k] = [p for p in v if p[0] <= last]
        elif k == 'status':
            out[k] = {s: h[:(last - day(0)).days + 1] for s, h in v.items()}
        else:
            out[k] = ([p for p in v[0] if p[0] <= last], [r for r in v[1] if r[0] <= last])
    return out


class NeverBackwards(unittest.TestCase):
    def test_a_directive_issued_after_the_last_close_changes_nothing(self):
        plain = B.build_book(records(), FS, 0.2)
        late = at(31)  # during day 31: the latest close in the data is day 30's
        pol = D.Policy([directive(1, 'family_ban', {'families': ['trend']}, late),
                        directive(2, 'max_drawdown', {'limit': 0.001}, late),
                        directive(3, 'solvency', {'reserve_months': 60}, late),
                        directive(4, 'long_hold', {'min_p_gain': 0.99, 'horizon_days': 2}, late)],
                       fixed_daily=1000.0, monthly_costs=30000.0)
        self.assertEqual(everything(B.build_book(records(), FS, 0.2, policy=pol)), everything(plain))

    def test_a_directive_issued_mid_way_changes_only_the_days_after_it(self):
        plain = everything(B.build_book(records(), FS, 0.2))
        pol = D.Policy([directive(1, 'family_ban', {'families': ['trend']}, at(15))])
        banned = everything(B.build_book(records(), FS, 0.2, policy=pol))
        self.assertEqual(upto(banned, day(14)), upto(plain, day(14)))
        self.assertNotEqual(banned, plain)


class Bans(unittest.TestCase):
    def test_family_ban_drops_the_family_from_the_next_close(self):
        pol = D.Policy([directive(1, 'family_ban', {'families': ['trend']}, at(15))])
        book = B.build_book(records(), FS, 0.2, policy=pol)
        t = Trader.model_validate(book.trader('directional-top3'))
        for r in t.rebalances:
            held = {h.strategy_id for h in r.holdings}
            if r.date >= day(15):
                self.assertFalse(held & {'a', 'c'}, r)
        self.assertEqual([h.strategy_id for h in t.holdings], ['b'])
        top1 = Trader.model_validate(book.trader('directional-top1'))
        self.assertEqual([h.strategy_id for h in top1.holdings], ['b'])
        # Strategies stay listed and ranked: a ban changes what traders hold, not the evidence.
        self.assertEqual(book.strategy('a')['rank'], 1)

    def test_symbol_ban_scoped_to_a_trader(self):
        pol = D.Policy([directive(1, 'symbol_ban', {'symbols': ['BTCUSDT']}, at(2), 'trader', 'directional-top3')])
        book = B.build_book(records(), FS, 0.2, policy=pol)
        self.assertEqual([h['strategy_id'] for h in book.trader('directional-top3')['holdings']], ['c'])
        self.assertIn('directive 1', ' '.join(r['reason'] for r in book.trader('directional-top3')['rebalances']))
        self.assertEqual(len(book.trader('directional-top3')['holdings']), 1)
        self.assertEqual({h['strategy_id'] for h in book.trader('directional-inverse_vol')['holdings']}, {'a', 'b', 'c'})

    def test_everything_barred_means_cash_and_says_why(self):
        pol = D.Policy([directive(1, 'family_ban', {'families': ['trend', 'breakout']}, at(10))])
        book = B.build_book(records(), FS, 0.2, policy=pol)
        t = book.trader('directional-top1')
        self.assertEqual(t['holdings'], [])
        self.assertEqual(t['rebalances'][0]['date'], day(10))
        self.assertIn('Holding cash', t['rebalances'][0]['reason'])
        self.assertIn('barred by a directive', t['rebalances'][0]['reason'])


class Limits(unittest.TestCase):
    def test_max_drawdown_tightens_probation_from_its_close(self):
        dip = [0.01] * 10 + [-0.03] + [0.01] * 19
        recs = [rec('d', dip)]
        plain = B.build_book(recs, FS, 0.2)
        self.assertNotIn('probation', plain.status_history('d'))
        pol = D.Policy([directive(1, 'max_drawdown', {'limit': 0.02}, at(5))])
        tight = B.build_book(recs, FS, 0.2, policy=pol)
        h = tight.status_history('d')
        self.assertEqual(h[11], 'probation')
        self.assertEqual(h[:11], plain.status_history('d')[:11])
        late = D.Policy([directive(1, 'max_drawdown', {'limit': 0.02}, at(13))])  # after the dip has healed
        self.assertEqual(B.build_book(recs, FS, 0.2, policy=late).status_history('d'), plain.status_history('d'))


class Solvency(unittest.TestCase):
    def test_reserve_holds_cash_once_costs_eat_into_it(self):
        # 20,000 of capital, 300 a day of costs, a 1-month reserve of 9,131: from about day 30 on the
        # NAV after costs no longer covers both, but well before that only the excess may be at risk.
        pol = D.Policy([directive(1, 'solvency', {'reserve_months': 1}, at(0, 0) - dt.timedelta(hours=1))],
                       fixed_daily=300.0, monthly_costs=300.0 * 30.4375)
        plain = B.build_book(records(), FS, 0.2)
        book = B.build_book(records(), FS, 0.2, policy=pol)
        t = book.trader('directional-top1')
        last = t['rebalances'][0]
        self.assertIn('Solvency', last['reason'])
        self.assertLess(sum(h['weight'] for h in t['holdings']), 1.0)
        self.assertNotEqual(book.fund_equity(), plain.fund_equity())

    def test_no_costs_no_change(self):
        pol = D.Policy([directive(1, 'solvency', {'reserve_months': 6}, at(0))])
        self.assertEqual(everything(B.build_book(records(), FS, 0.2, policy=pol)),
                         everything(B.build_book(records(), FS, 0.2)))


class LongHold(unittest.TestCase):
    def test_a_losing_holding_unlikely_to_recover_is_cut(self):
        loser = [0.02] * 8 + [-0.02] * 22
        recs = [rec('l', loser, family='trend')]
        fs = B.FundSettings(min_days=5, trail_days=100, supervisor_every_days=3)
        plain = B.build_book(recs, fs, 0.9)
        self.assertEqual([h['strategy_id'] for h in plain.trader('directional-top1')['holdings']], ['l'])
        pol = D.Policy([directive(1, 'long_hold', {'min_p_gain': 0.5, 'horizon_days': 40}, at(2))])
        book = B.build_book(recs, fs, 0.9, policy=pol)
        t = book.trader('directional-top1')
        self.assertEqual(t['holdings'], [])
        self.assertIn('Long hold', t['rebalances'][0]['reason'])
        # While it was above its cost the directive left it alone.
        self.assertEqual(upto(everything(book), day(10)), upto(everything(plain), day(10)))


if __name__ == '__main__':
    unittest.main()
