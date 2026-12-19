"""Directive parameters as the Directives page sends them (docs/ceo-plan.md, work package 20).

A note carries its text in params.text: the CEO's words for the agents and the assistant, apart
from the reason. The page sends limits as params.limit and scopes a long hold with scope_kind.
"""
import datetime as dt
import unittest

from trading_agents.ceo import directives as D
from trading_agents.models import DirectiveIn

NOW = dt.datetime(2026, 12, 19, 10, 0, tzinfo=dt.timezone.utc)


def check(**kw):
    d = DirectiveIn(reason='because', **kw)
    return D.validate(d, NOW)


class NoteText(unittest.TestCase):
    def test_a_note_keeps_its_text(self):
        self.assertEqual(check(type='note', params={'text': ' Keep it simple '}), {'text': 'Keep it simple'})

    def test_a_note_needs_text(self):
        with self.assertRaises(ValueError):
            check(type='note', params={})
        with self.assertRaises(ValueError):
            check(type='note', params={'text': '   '})

    def test_the_summary_quotes_the_note(self):
        self.assertIn('Keep it simple', D.summary('note', 'fund', None, {'text': 'Keep it simple'}))


class Limits(unittest.TestCase):
    def test_limits_are_sent_as_limit(self):
        self.assertEqual(check(type='max_drawdown', params={'limit': 0.2}), {'limit': 0.2})
        self.assertEqual(check(type='max_gross_leverage', params={'limit': 1.5}), {'limit': 1.5})

    def test_a_long_hold_on_one_strategy_uses_the_scope(self):
        p = check(type='long_hold', scope_kind='strategy', scope_id='trend_1d',
                  params={'min_p_gain': 0.6, 'horizon_days': 1825})
        self.assertEqual(p, {'min_p_gain': 0.6, 'horizon_days': 1825})


if __name__ == '__main__':
    unittest.main()
