"""The owner's money questions (ceo/owner.py). The fund pays costs, salary and owner money in the simulation as it
would in production, so no answer may say "paper" as a reason. Synthetic numbers exercise the rules only."""
import datetime as dt
import unittest

from trading_agents.ceo import owner as O
from trading_agents.models import OwnerAnswer

D = dt.date(2026, 12, 21)
NOW = dt.datetime(2026, 12, 22, 22, 0, tzinfo=dt.timezone.utc)
FLOORS = {'Directional': 10000.0, 'Market-neutral': 10000.0}


def band(values):
    return [dict(month=i, p10=v, p50=v, p90=v) for i, v in enumerate(values)]


def money(**kw):
    base = dict(start=dt.date(2026, 12, 1), floors=FLOORS, nav=19987.0, as_of=D, costs_monthly=0.0, salary_monthly=0.0,
                reserve_months=6.0, income_monthly=-13.0, forecast=None, desk=None)
    base.update(kw)
    return O.Money(**base)


def by_key(xs):
    for x in xs:
        OwnerAnswer.model_validate(x)
    return {x['key']: x for x in xs}


class NeverPaper(unittest.TestCase):
    def test_no_answer_gives_paper_as_a_reason(self):
        cases = [money(), money(costs_monthly=1500, salary_monthly=1000, forecast=dict(horizon_months=24,
                                                                                        band=band([19987] * 25)))]
        for m in cases:
            for a in O.answers(m, NOW):
                self.assertNotIn('paper', (a['answer'] + a['why']).lower(), a)


class Start(unittest.TestCase):
    def test_starting_amount_its_split_and_where_it_is_set(self):
        a = by_key(O.answers(money(), NOW))['start']
        self.assertEqual(a['answer'], '$20,000 on Dec 1, 2026')
        self.assertIn('$10,000 for Directional and $10,000 for Market-neutral', a['why'])
        self.assertIn('directional_capital', a['why'])
        self.assertIn('rewrites their history', a['why'])

    def test_owner_money_is_counted_in_what_went_in(self):
        a = by_key(O.answers(money(owner_in=5000.0, nav=24987.0), NOW))
        self.assertIn('you put in $5,000', a['start']['why'])
        self.assertEqual(a['worth']['answer'], '$24,987, down $13')


class AddMoney(unittest.TestCase):
    def test_without_costs_nothing_needs_covering_and_it_says_how_to_get_a_real_answer(self):
        a = by_key(O.answers(money(), NOW))['add']
        self.assertTrue(a['answer'].startswith('No'))
        self.assertEqual(a['link'], '/ceo/settings?form=costs')

    def test_below_the_reserve_now_says_how_much_now(self):
        a = by_key(O.answers(money(nav=5000.0, costs_monthly=1000.0), NOW))['add']
        self.assertEqual(a['answer'], 'Yes: about $1,000 now')
        self.assertEqual(a['status'], 'warn')

    def test_the_forecast_says_how_much_and_by_when(self):
        f = dict(horizon_months=24, band=band([19987, 15000, 9000, 4000]))
        a = by_key(O.answers(money(costs_monthly=1000.0, forecast=f), NOW))['add']
        # the reserve is 6 x $1,000; the worst tenth falls to $4,000 in month 3
        self.assertEqual(a['answer'], 'Yes: about $2,000 by Mar 22, 2027')

    def test_no_when_the_worst_tenth_stays_above_the_reserve(self):
        f = dict(horizon_months=24, band=band([19987] * 25))
        a = by_key(O.answers(money(costs_monthly=1000.0, forecast=f), NOW))['add']
        self.assertEqual((a['answer'], a['status']), ('No', 'ok'))
        self.assertIn('for the next 12 months', a['why'])


class Salary(unittest.TestCase):
    def test_no_salary_set_says_the_most_capital_can_pay_and_what_trading_must_earn(self):
        a = by_key(O.answers(money(costs_monthly=200.0), NOW))['salary']
        most = 19987 / 18 - 200
        self.assertEqual(a['answer'], f'Up to about ${most:,.0f} a month')
        self.assertIn('trading has to earn', a['why'])
        self.assertIn('Set your salary', a['link_text'])

    def test_an_affordable_salary_is_a_yes_with_how_long_capital_covers_it(self):
        f = dict(horizon_months=24, band=band([19987] * 25))
        a = by_key(O.answers(money(costs_monthly=1200.0, salary_monthly=1000.0, forecast=f), NOW))['salary']
        self.assertEqual((a['answer'], a['status']), ('Yes: $1,000 a month', 'ok'))
        self.assertIn('beyond the reserve', a['why'])

    def test_an_unaffordable_salary_says_what_to_add_and_by_when(self):
        f = dict(horizon_months=24, band=band([19987, 12000, 4000]))
        a = by_key(O.answers(money(costs_monthly=3000.0, salary_monthly=2500.0, forecast=f), NOW))['salary']
        # reserve 6 x $3,000 = $18,000: first short in month 1, deepest $14,000 in month 2
        self.assertTrue(a['answer'].startswith('Only if you add about $14,000 by Jan'), a['answer'])
        self.assertEqual(a['status'], 'warn')


class Trading(unittest.TestCase):
    def desk(self, status, **kw):
        base = dict(name='trend 1d', status=status, reason=None, late=False, trade_count=2,
                    last_decision_at=NOW - dt.timedelta(hours=22), next_decision_at=NOW + dt.timedelta(hours=2))
        base.update(kw)
        return base

    def test_desk_off_is_unknown(self):
        self.assertEqual(by_key(O.answers(money(), NOW))['trading']['status'], 'unknown')

    def test_positions_open(self):
        a = by_key(O.answers(money(desk=[self.desk('holding', name='carry', next_decision_at=NOW + dt.timedelta(hours=7)), self.desk('flat')]), NOW))['trading']
        self.assertEqual(a['answer'], 'Yes: 1 position open')
        self.assertIn('1 of 2 strategies hold a position (carry)', a['why'])
        self.assertIn('Last decision 22 hours ago', a['why'])
        self.assertIn('Next: trend 1d in 2 hours', a['why'])

    def test_all_flat_by_choice_and_stuck_strategies_say_so(self):
        flat = by_key(O.answers(money(desk=[self.desk('flat')]), NOW))['trading']
        self.assertTrue(flat['answer'].startswith('Watching'))
        stuck = by_key(O.answers(money(desk=[self.desk('waiting', reason='no BTCUSDT 1h prices yet', late=True)]),
                                 NOW))['trading']
        self.assertEqual(stuck['status'], 'warn')
        self.assertIn('no BTCUSDT 1h prices yet', stuck['why'])
        self.assertIn('overdue', stuck['why'])


if __name__ == '__main__':
    unittest.main()
