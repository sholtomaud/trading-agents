"""The fund in plain words (briefing.py): where the money is, the last decision, why it is quiet, how it is doing
and how fresh that is. Synthetic curves exercise the wording rules only; nothing here is a return (AGENTS.md)."""
import datetime as dt
import math
import unittest

from trading_agents import briefing as BR
from trading_agents import fund as B
from trading_agents.config import FundSettings

D0 = dt.date(2026, 1, 1)


def day(i):
    return D0 + dt.timedelta(days=i)


def curve(returns, capital=10000.0):
    out, v = [(day(0), capital)], capital
    for i, r in enumerate(returns):
        v *= 1 + r
        out.append((day(i + 1), v))
    return out


def rec(sid, returns, floor='directional', bench=None, symbols=('BTCUSDT',)):
    b = None if bench is None else {'name': 'buy-and-hold', 'equity': curve(bench)}
    return B.Record(id=sid, name=sid, floor=floor, family='trend', source='lab', discovered_by='r1-0001',
                    symbols=list(symbols), params={}, params_summary='', code_hash='x', frozen_on=day(0),
                    forward_start=day(0), trial_id=None, backtest={}, equity=curve(returns), benchmark=b, trades=3,
                    created_at=day(0))


def wobble(n, mean, amp=0.004):
    return [mean + amp * math.sin(0.9 * i) for i in range(n)]


FS = FundSettings(min_days=5, trail_days=5, supervisor_every_days=3)
N = 20
FALLING = [-0.01] * N


def book(records, fs=FS):
    return B.build_book(records, fs, max_drawdown=0.5)


def by_key(doc):
    return {x['key']: x for x in doc['lines']}


class Empty(unittest.TestCase):
    def test_no_marked_day_says_so(self):
        doc = BR.briefing(book([]), judge_days=90)
        self.assertIsNone(doc['as_of'])
        self.assertEqual(doc['lines'], [])
        self.assertIn('no marked day yet', doc['summary'])


class Moving(unittest.TestCase):
    def setUp(self):
        # trend goes flat (out of the market) for its last five days; carry keeps earning
        trend = wobble(N - 5, 0.002) + [0.0] * 5
        self.b = book([rec('trend', trend, bench=FALLING),
                       rec('carry', wobble(N, 0.001, 0.001), floor='market_neutral', symbols=('BTCUSDT', 'ETHUSDT'))],
                      fs=FundSettings(min_days=5, trail_days=5, supervisor_every_days=3, market_neutral_capital=2000.0))
        self.doc = BR.briefing(self.b, judge_days=90)

    def test_holdings_split_into_in_the_market_and_idle(self):
        held = {x['id']: x for x in BR.holdings(self.b)}
        self.assertIs(held['trend']['flat'], True)
        self.assertIs(held['carry']['flat'], False)
        now = self.b.fund_equity()[-1][1]
        self.assertAlmostEqual(self.doc['in_market_share'], held['carry']['usd'] / now)

    def test_where_the_money_is_names_what_is_in_the_market_and_what_is_idle(self):
        text = by_key(self.doc)['position']['text']
        self.assertIn('in the market, in carry', text)
        self.assertIn('trend, out of the market right now', text)

    def test_quiet_fund_explains_why_and_calls_avoiding_a_fall_not_skill(self):
        self.assertLess(self.doc['in_market_share'], BR.QUIET_SHARE)
        why = by_key(self.doc)['why_quiet']['text']
        self.assertIn(f'Over the same {N} days BTC moved', why)
        self.assertIn('avoided that fall', why)
        self.assertIn('nothing yet about skill', why)

    def test_results_say_too_early_before_the_judging_period_and_give_no_sharpe(self):
        how = by_key(self.doc)['results']['text']
        self.assertIn(f'After {N} days of paper trading', how)
        self.assertIn('too short to judge', how)
        self.assertIn(f'{90 - N} to go', how)
        self.assertNotIn('Forward Sharpe', how)

    def test_results_give_the_sharpe_once_the_judging_period_is_over(self):
        how = by_key(BR.briefing(self.b, judge_days=N))['results']['text']
        self.assertNotIn('too short', how)
        self.assertIn('Forward Sharpe', how)

    def test_last_decision_and_freshness(self):
        lines = by_key(self.doc)
        self.assertTrue(lines['last_change']['text'].startswith(('Jan ',)))
        self.assertEqual(lines['last_change']['link'], '/events')
        self.assertIn(f'close of Jan {N + 1}, 2026 (UTC)', lines['freshness']['text'])
        self.assertIn('Strategies trade at their own pace', lines['freshness']['text'])

    def test_summary(self):
        self.assertTrue(self.doc['summary'].startswith(f'Paper fund, day {N}: '))
        self.assertIn('in the market, the rest in cash', self.doc['summary'])



class AllCash(unittest.TestCase):
    def test_every_held_strategy_flat_reads_as_all_cash(self):
        b = book([rec('trend', wobble(N - 5, 0.002) + [0.0] * 5, bench=FALLING)])
        doc = BR.briefing(b, judge_days=90)
        if BR.holdings(b):
            self.assertIn('effectively in cash', by_key(doc)['position']['text'])
        else:
            self.assertIn('no trader holds a strategy', by_key(doc)['position']['text'])
        self.assertIn('all in cash', doc['summary'])
        self.assertEqual(doc['in_market_share'], 0.0)


class Model(unittest.TestCase):
    def test_the_fund_api_carries_the_briefing(self):
        from trading_agents.models import Briefing
        b = book([rec('trend', wobble(N, 0.002), bench=FALLING)])
        Briefing.model_validate(BR.briefing(b, judge_days=90))

    def test_judge_days_is_a_fund_setting(self):
        self.assertEqual(FundSettings().judge_days, 90)


if __name__ == '__main__':
    unittest.main()


class Api(unittest.TestCase):
    """GET /api/fund on the golden seeds carries the briefing and the judging period."""

    def test_fund_serves_the_briefing(self):
        import shutil
        import tempfile
        from fastapi.testclient import TestClient
        from trading_agents import config
        from trading_agents.app import create_app
        from trading_agents.models import Fund
        from trading_agents.source import RunDirSource
        from tests.helpers import GOLDEN
        d = tempfile.mkdtemp(prefix='ta-brief-')
        try:
            s = config.Settings(data_dir=d, runs_dir=GOLDEN)
            app = create_app(s, RunDirSource(s.runs_dir))
            r = TestClient(app).get('/api/fund')
            self.assertEqual(r.status_code, 200, r.text)
            fund = Fund.model_validate(r.json())
            self.assertEqual(fund.judge_days, 90)
            self.assertIsNotNone(fund.briefing)
            self.assertEqual(fund.briefing.as_of, fund.as_of)
            keys = [x.key for x in fund.briefing.lines]
            self.assertEqual(keys[0], 'position')
            self.assertIn('results', keys)
            self.assertIn('freshness', keys)
        finally:
            shutil.rmtree(d, True)


class FromFloorRisk(unittest.TestCase):
    """With each floor's risk (exposure.py), where the money is comes from real positions, not an estimate."""

    def risk(self, name, equity, in_market=0.0, waiting=0.0, cash=0.0, unknown=0.0, summary=''):
        return dict(equity=equity, in_market=in_market, waiting=waiting, cash=cash, unknown=unknown,
                    summary=summary or f'{name} summary.')

    def setUp(self):
        self.b = book([rec('trend', wobble(N, 0.002), bench=FALLING)])
        now = self.b.fund_equity()[-1][1]
        self.now = now
        self.risks = {'directional': self.risk('Directional', now - 10000, in_market=1500.0, waiting=2000.0,
                                               cash=now - 10000 - 3500.0, summary='Directional holds $1,500 of BTC.'),
                      'market_neutral': self.risk('Market-neutral', 10000.0, cash=10000.0,
                                                  summary='Market-neutral holds no positions.')}

    def test_shares_come_from_the_floors_positions(self):
        doc = BR.briefing(self.b, judge_days=90, risks=self.risks)
        self.assertAlmostEqual(doc['in_market_share'], 1500.0 / self.now)
        text = by_key(doc)['position']['text']
        self.assertIn('$1,500', text)
        self.assertIn('in positions', text)
        self.assertIn('$2,000 is with strategies waiting for a signal', text)
        self.assertIn('Directional holds $1,500 of BTC.', text)
        self.assertIn('Market-neutral holds no positions.', text)
        self.assertEqual(by_key(doc)['position']['link'], '/floors/directional')

    def test_unknown_positions_are_said_not_hidden(self):
        self.risks['market_neutral'] = self.risk('Market-neutral', 10000.0, unknown=10000.0)
        text = by_key(BR.briefing(self.b, judge_days=90, risks=self.risks))['position']['text']
        self.assertIn('$10,000 is with strategies whose positions are not known yet', text)


class AllCashFromFloorRisk(unittest.TestCase):
    def test_all_cash_is_one_short_sentence(self):
        b = book([rec('trend', wobble(N, 0.002), bench=FALLING)])
        risks = {'directional': dict(in_market=0.0, waiting=0.0, cash=10000.0, unknown=0.0, summary='long words'),
                 'market_neutral': dict(in_market=0.0, waiting=0.0, cash=10000.0, unknown=0.0, summary='more')}
        text = by_key(BR.briefing(b, judge_days=90, risks=risks))['position']['text']
        self.assertTrue(text.startswith('All $'))
        self.assertIn('no trader has given it to a strategy', text)
        self.assertNotIn('long words', text)
