"""Starting the fund again (GET and POST /api/fund/start): new amounts per floor, counted from a chosen day.

The fund it replaces is kept in a list. Strategies keep their own forward records: they are evidence about the
strategies, not the fund's money. Synthetic curves exercise the mechanics only (AGENTS.md).
"""
import dataclasses
import datetime as dt
import sqlite3
import unittest
import unittest.mock

from trading_agents import fund as B
from trading_agents.models import FundStart, Headline, Owner, Treasury

from tests.test_ceo_api import COSTS, Base
from tests.test_fund_book import FS, day, rec, wobble

LAST = dt.date(2026, 12, 15)      # the golden fund's latest mark


def book(start=None, fs=FS, n=12):
    recs = [rec('a', wobble(n, 0.01)), rec('b', wobble(n, 0.004, phase=1)),
            rec('m', wobble(n, 0.002), floor='market_neutral')]
    return B.build_book(recs, fs, max_drawdown=0.2, start=start)


class BookFromADay(unittest.TestCase):
    def test_the_fund_begins_with_its_capital_on_that_day(self):
        fs = dataclasses.replace(FS, directional_capital=3000.0, market_neutral_capital=1000.0)
        b = book(day(8), fs)
        eq = b.fund_equity()
        self.assertEqual(eq[0], (day(8), 4000.0))
        self.assertEqual(eq[-1][0], day(12))
        self.assertEqual(b.start, day(8))
        self.assertEqual(b.fund()['forward']['days'], 4)
        for tid in b.trader_ids('directional'):
            t = b.trader(tid)
            self.assertEqual(t['equity'][0], (day(8), 600.0))
            self.assertEqual(t['forward']['days'], 4)
            self.assertTrue(all(x['date'] >= day(8) for x in t['rebalances']))

    def test_traders_use_the_evidence_from_before_the_start(self):
        b = book(day(8))
        self.assertTrue(b.trader('directional-top1')['rebalances'][-1]['holdings'])
        whole, later = book().strategy('a'), b.strategy('a')
        for k in ('equity', 'forward', 'status', 'rank'):
            self.assertEqual(whole[k], later[k])

    def test_a_decision_never_uses_a_later_day(self):
        short, long_ = book(day(8), n=10), book(day(8), n=12)
        self.assertEqual(long_.fund_equity()[:3], short.fund_equity())

    def test_supervisors_count_their_days_from_the_start(self):
        sup = book(day(7)).supervisor_history('directional')
        self.assertEqual([d for d, _ in sup], [day(7), day(10)])
        self.assertEqual(sup[0][1], [0.2] * 5)

    def test_from_the_latest_close_it_is_a_new_fund_already_invested(self):
        b = book(day(12))
        self.assertEqual(b.fund_equity(), [(day(12), 20000.0)])
        self.assertEqual(b.fund()['forward']['days'], 0)
        self.assertTrue(b.trader('directional-top1')['holdings'])

    def test_a_start_before_the_first_day_changes_nothing(self):
        self.assertEqual(book(day(-5)).fund(), book().fund())

    def test_a_floor_with_no_day_since_the_start_counts_at_its_capital(self):
        recs = [rec('a', wobble(12, 0.01)), rec('m', wobble(4, 0.002), floor='market_neutral')]
        b = B.build_book(recs, FS, max_drawdown=0.2, start=day(8))
        self.assertEqual(b.fund_equity()[0], (day(8), 20000.0))
        self.assertEqual(b.floor('market_neutral')['equity_now'], 10000.0)
        self.assertEqual(b.floor('market_neutral')['equity'], [])


class Api(Base):
    def begin(self, app, status=200, **body):
        doc = self.post(app, '/api/fund/start', dict(dict(directional=30000, market_neutral=5000, start='2026-12-10'),
                                                     **body), status=status)
        return FundStart.model_validate(doc) if status == 200 else doc

    def test_before_any_reset(self):
        s = FundStart.model_validate(self.get(self.app(), '/api/fund/start'))
        self.assertEqual((s.directional, s.market_neutral, s.total), (10000, 10000, 20000))
        self.assertEqual(s.start, s.earliest)
        self.assertEqual(s.latest, LAST)
        self.assertIsNone(s.reset_at)
        self.assertEqual(s.earlier, [])

    def test_every_figure_counts_from_the_new_start(self):
        app = self.app(costs=COSTS)
        before = self.get(app, '/api/fund')
        nav = self.get(app, '/api/treasury')['nav']
        s = self.begin(app)
        self.assertEqual((s.total, s.start), (35000, dt.date(2026, 12, 10)))
        self.assertIsNotNone(s.reset_at)
        f = self.get(app, '/api/fund')
        self.assertEqual((f['capital'], f['forward']['days']), (35000, 5))
        self.assertEqual({x['id']: x['capital'] for x in f['floors']}, {'directional': 30000, 'market_neutral': 5000})
        t = Treasury.model_validate(self.get(app, '/api/treasury'))
        self.assertEqual(t.cash_flow[0].date, dt.date(2026, 12, 11))
        daily = sum(getattr(COSTS, k) for k in ('hosting_monthly', 'salary_monthly', 'other_monthly',
                                                'compute_monthly')) / 30.4375
        self.assertAlmostEqual(t.nav, f['equity_now'] - 5 * daily, places=1)
        a = Owner.model_validate(self.get(app, '/api/owner')).answers[0]
        self.assertEqual(a.answer, '$35,000 on Dec 10, 2026')
        self.assertNotIn('settings file', a.why)
        old, = s.earlier
        self.assertEqual((old.capital, old.end), (before['capital'], LAST))
        self.assertAlmostEqual(old.worth, nav, places=2)
        self.assertAlmostEqual(old.change, nav - 20000, places=2)

    def test_from_the_latest_close_every_page_still_answers(self):
        app = self.app(costs=COSTS)
        self.begin(app, start=None)
        f = self.get(app, '/api/fund')
        self.assertEqual(f['equity_now'], 35000)
        self.assertNotIn('missed that rise', ' '.join(x['text'] for x in f['briefing']['lines']))
        for path in ('/api/headline', '/api/runway', '/api/treasury', '/api/owner', '/api/overnight', '/api/floors',
                     '/api/floors/directional', '/api/floors/directional/risk', '/api/floors/market_neutral/risk-calls',
                     '/api/traders/directional-top1', '/api/strategies', '/api/markets', '/api/alerts', '/api/events'):
            self.get(app, path)

    def test_owner_money_from_before_the_reset_is_not_in_the_new_fund(self):
        app = self.app()
        self.post(app, '/api/capital', dict(usd=2500, note='top-up'))
        old, = self.begin(app, start=None).earlier
        self.assertEqual(old.owner_money, 2500)
        self.assertAlmostEqual(old.change, old.worth - 22500, places=2)
        self.assertAlmostEqual(self.get(app, '/api/treasury')['nav'], 35000, places=2)
        self.assertEqual(self.get(app, '/api/owner')['flows'], [])
        self.now += dt.timedelta(minutes=1)
        self.post(app, '/api/capital', dict(usd=100))
        self.assertAlmostEqual(self.get(app, '/api/treasury')['nav'], 35100, places=2)

    def test_it_survives_a_restart_and_settings_saved_before_or_after(self):
        app = self.app()
        self.begin(app)
        self.post(app, '/api/settings/risk', dict(values=dict(max_gross_leverage=2)), status=200)
        for a in (app, self.app()):
            self.assertEqual(self.get(a, '/api/fund')['capital'], 35000)
            self.assertEqual(a.state.ctx.settings.fund.capital('directional'), 30000)
            self.assertEqual(a.state.ctx.settings.max_gross_leverage, 2)

    def test_a_second_reset_keeps_both_earlier_funds_newest_first(self):
        app = self.app()
        self.begin(app)
        self.now += dt.timedelta(minutes=1)
        s = self.begin(app, directional=100, market_neutral=100, start='2026-12-12')
        self.assertEqual([x.capital for x in s.earlier], [35000, 20000])
        self.assertEqual(s.earlier[0].start, dt.date(2026, 12, 10))

    def test_the_forecast_and_trend_start_over_and_nothing_is_deleted(self):
        app = self.app(costs=COSTS)
        self.get(app, '/api/headline')
        db = sqlite3.connect(app.state.ctx.settings.ceo_db)
        self.addCleanup(db.close)
        count = lambda t: db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]  # noqa: E731
        runs, alerts = count('runway_runs'), count('alerts')
        self.now += dt.timedelta(days=1)
        self.begin(app)
        doc = self.get(app, '/api/runway')
        self.assertEqual((doc['latest']['evidence_days'], doc['history']), (5, []))
        self.assertGreater(count('runway_runs'), runs)
        self.assertGreaterEqual(count('alerts'), alerts)
        h = Headline.model_validate(self.get(app, '/api/headline'))
        self.assertTrue(all(i.trend is None for i in h.indicators))

    def test_it_is_logged_and_the_new_funds_decisions_are_too(self):
        app = self.app()
        fund = app.state.ctx.fund
        fund.announce()
        self.begin(app, start=None)
        kinds = {i['kind'] for i in fund.pending_events()}
        self.assertIn('capital_split', kinds)
        self.assertNotIn('strategy_ranked', kinds)
        fund.announce()
        self.assertEqual(fund.pending_events(), [])
        self.assertTrue(any('$35,000' in e['message'] for e in self.get(app, '/api/events')))

    def test_the_market_boards_read_the_new_funds_days_only(self):
        app = self.app()
        self.begin(app)
        seen = []
        markets = app.state.ctx.markets
        with unittest.mock.patch('trading_agents.markets.service.fund_row', side_effect=seen.append):
            markets.read_fund()
        self.assertEqual((seen[0][0], len(seen[0])), ((dt.date(2026, 12, 10), 35000.0), 6))

    def test_what_it_refuses(self):
        app = self.app()
        for body in (dict(directional=0), dict(market_neutral=-5), dict(directional=1e12), dict(start='2026-12-16'),
                     dict(start='2020-01-01')):
            self.begin(app, status=422, **body)
        self.assertEqual(FundStart.model_validate(self.get(app, '/api/fund/start')).earlier, [])


if __name__ == '__main__':
    unittest.main()
