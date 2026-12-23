"""Can the CEO go to sleep (ceo/overnight.py)? One verdict, the checks behind it, the worst plausible night, what
happened in the last 12 hours, and the series for three charts. Synthetic numbers exercise the rules only."""
import datetime as dt
import unittest

from trading_agents.ceo import overnight as N
from trading_agents.models import Overnight

NOW = dt.datetime(2026, 12, 22, 22, 0, tzinfo=dt.timezone.utc)
D0 = dt.date(2026, 12, 1)


def days(values, start=D0):
    return [(start + dt.timedelta(days=i), float(v)) for i, v in enumerate(values)]


def desk_state(name='Trend', status='holding', late=False, nxt=2):
    return dict(id=name.lower(), name=name, status=status, reason=None, late=late,
                last_decision_at=NOW - dt.timedelta(hours=1), next_decision_at=NOW + dt.timedelta(hours=nxt),
                trade_count=3)


def night(**kw):
    base = dict(now=NOW, host='127.0.0.1', feed='ok', prices_live=True, desk=[desk_state()],
                nav_series=days([20000, 20100, 20050]), btc=days([100, 95, 101]), limit=0.10, warn=0.5,
                critical=0.75, net=5000.0, top_up=(0.0, None), alerts=[], events=[], markets=['Binance'])
    base.update(kw)
    return N.Night(**base)


def check(doc, key):
    return next(c for c in doc['checks'] if c['key'] == key)


class Verdict(unittest.TestCase):
    def test_all_well_says_safe_but_names_the_computer_it_runs_on(self):
        doc = N.overnight(night())
        Overnight.model_validate(doc)
        self.assertEqual(doc['verdict']['status'], 'ok')
        self.assertIn('Safe to sleep', doc['verdict']['text'])
        self.assertIn('this computer stays awake and online', doc['verdict']['text'])
        self.assertIn('127.0.0.1', check(doc, 'host')['text'])

    def test_the_worst_check_sets_the_verdict_and_its_fix_is_the_headline(self):
        doc = N.overnight(night(desk=[desk_state(late=True)]))
        self.assertEqual(doc['verdict']['status'], 'warn')
        self.assertEqual(doc['verdict']['text'], check(doc, 'strategies')['fix'])

    def test_money_needed_now_is_the_thing_to_fix_tonight(self):
        doc = N.overnight(night(top_up=(1500.0, NOW.date())))
        self.assertEqual(doc['verdict']['status'], 'bad')
        self.assertIn('$1,500', doc['verdict']['text'])

    def test_desk_off_means_nothing_trades_overnight(self):
        doc = N.overnight(night(desk=None))
        c = check(doc, 'strategies')
        self.assertEqual(c['status'], 'warn')
        self.assertIn('once a day', c['text'])
        self.assertIn('[desk]', c['fix'])

    def test_prices_down_is_bad(self):
        doc = N.overnight(night(feed='down', prices_live=False))
        self.assertEqual(check(doc, 'prices')['status'], 'bad')
        self.assertEqual(doc['verdict']['status'], 'bad')

    def test_no_feed_at_all_says_how_to_set_one_up(self):
        c = check(N.overnight(night(feed_kind='none', prices_live=False)), 'prices')
        self.assertEqual(c['status'], 'warn')
        self.assertIn('[feed] kind', c['fix'])

    def test_a_critical_alert_is_bad(self):
        doc = N.overnight(night(alerts=[dict(level='critical', message='Runway under 3 months')]))
        self.assertEqual(check(doc, 'alerts')['status'], 'bad')
        self.assertIn('Runway under 3 months', doc['verdict']['text'])

    def test_only_the_markets_traded_are_named(self):
        doc = N.overnight(night())
        self.assertIn('Binance', check(doc, 'host')['text'])
        self.assertIn('stock-exchange clocks', check(doc, 'host')['text'])


class WorstNight(unittest.TestCase):
    def test_long_fund_on_btc_worst_day(self):
        # BTC's worst day here is -5% (100 -> 95); 5000 long loses 250; room to the limit is 20050 - 0.9 * 20100
        doc = N.overnight(night())
        w = doc['worst']
        self.assertAlmostEqual(w['loss'], 250.0)
        self.assertAlmostEqual(w['room'], 20050 - 0.9 * 20100)
        self.assertIn('−5.0%', w['text'])
        self.assertIn('next daily close', w['response'])
        self.assertIn('own rules', w['response'])

    def test_a_loss_beyond_the_room_warns(self):
        doc = N.overnight(night(net=40000.0))
        self.assertEqual(check(doc, 'limit')['status'], 'warn')

    def test_all_in_cash_cannot_lose_on_prices(self):
        w = N.overnight(night(net=0.0))['worst']
        self.assertEqual(w['loss'], 0.0)
        self.assertIn('in cash', w['text'])

    def test_unknown_positions_are_said_not_guessed(self):
        w = N.overnight(night(net=None))['worst']
        self.assertIsNone(w['loss'])


class Recap(unittest.TestCase):
    def test_last_12_hours_only_newest_first(self):
        evs = [dict(ts=NOW - dt.timedelta(hours=h), kind='position_opened', message=f'm{h}') for h in (1, 5, 13)]
        r = N.overnight(night(events=evs))['recap']
        self.assertEqual([x['message'] for x in r['events']], ['m1', 'm5'])
        self.assertIn('2 events', r['text'])

    def test_quiet_night_says_so(self):
        self.assertIn('Nothing happened', N.overnight(night())['recap']['text'])


class Charts(unittest.TestCase):
    def test_value_against_btc_held_from_the_same_start_and_fall_from_peak(self):
        doc = N.overnight(night())
        self.assertEqual(doc['value'][0], dict(date=D0, fund=20000.0, btc=20000.0))
        self.assertAlmostEqual(doc['value'][1]['btc'], 19000.0)
        self.assertAlmostEqual(doc['drawdown'][2]['fall'], 1 - 20050 / 20100)
        self.assertEqual(doc['limit'], 0.10)



from tests.test_ceo_api import COSTS, Base  # noqa: E402


class Api(Base):
    def test_overnight_on_golden(self):
        doc = Overnight.model_validate(self.get(self.app(costs=COSTS), '/api/overnight'))
        self.assertEqual([c.key for c in doc.checks], ['host', 'prices', 'strategies', 'limit', 'money', 'alerts'])
        self.assertIn(doc.verdict.status, ('ok', 'warn', 'bad'))
        self.assertTrue(doc.value and doc.value[0].btc is not None)
        self.assertEqual(len(doc.value), len(doc.drawdown))
        self.assertEqual(doc.worst.loss, 0.0)   # the golden fund is in cash
        self.assertNotIn('paper', doc.model_dump_json().lower())


if __name__ == '__main__':
    unittest.main()
