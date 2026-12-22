"""Directives (ceo/directives.py, work package 20): typed, scoped, versioned, never edited in place,
applied from the next decision point and never backwards."""
import datetime as dt
import os
import shutil
import tempfile
import unittest

from trading_agents.ceo import directives as D
from trading_agents.ceo.store import CeoStore
from trading_agents.models import Directive, DirectiveBreach, DirectiveIn

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 19, 10, 0, tzinfo=UTC)


def din(type_, params=None, scope_kind='fund', scope_id=None, reason='Because I said so', expires_at=None):
    return DirectiveIn(type=type_, scope_kind=scope_kind, scope_id=scope_id, params=params or {}, reason=reason,
                       expires_at=expires_at)


class Validation(unittest.TestCase):
    def test_each_type_accepts_its_parameters(self):
        good = [din('solvency', {'reserve_months': 6}),
                din('long_hold', {'min_p_gain': 0.6, 'horizon_days': 1825}),
                din('long_hold', {'min_p_gain': 0.6, 'horizon_days': 365}, 'strategy', 'trend_1d'),
                din('max_gross_leverage', {'limit': 2}),
                din('max_drawdown', {'limit': 0.15}, 'floor', 'directional'),
                din('symbol_ban', {'symbols': ['dogeusdt']}),
                din('family_ban', {'families': ['breakout']}, 'room', 'room-2'),
                din('cost_budget', {'monthly_usd': 300}),
                din('note', {'text': 'Long term.'}, reason='We are a long-term fund.')]
        for d in good:
            with self.subTest(d.type):
                out = D.validate(d, NOW)
                self.assertIsInstance(out, dict)
        self.assertEqual(D.validate(good[5], NOW)['symbols'], ['DOGEUSDT'])
        self.assertEqual(D.validate(good[1], NOW), {'min_p_gain': 0.6, 'horizon_days': 1825})

    def test_bad_directives_are_refused(self):
        bad = [din('solvency', {}), din('solvency', {'reserve_months': -1}), din('solvency', {'reserve_months': 'x'}),
               din('solvency', {'reserve_months': 6}, 'floor', 'directional'),
               din('long_hold', {'min_p_gain': 1.2, 'horizon_days': 30}),
               din('long_hold', {'min_p_gain': 0.5, 'horizon_days': 0}),
               din('max_gross_leverage', {'limit': 0}), din('max_drawdown', {'limit': 1.5}),
               din('symbol_ban', {'symbols': []}), din('symbol_ban', {'symbols': ['BTC-USD']}),
               din('family_ban', {'families': ['astrology']}),
               din('cost_budget', {'monthly_usd': -5}), din('cost_budget', {'monthly_usd': 5}, 'floor', 'directional'),
               din('note', {'x': 1}), din('note', {}, reason='  '),
               din('solvency', {'reserve_months': 6, 'extra': 1}),
               din('max_drawdown', {'limit': 0.1}, 'floor', None),
               din('max_drawdown', {'limit': 0.1}, 'floor', 'sideways'),
               din('max_drawdown', {'limit': 0.1}, 'fund', 'directional'),
               din('note', {'text': 'x'}, expires_at=NOW - dt.timedelta(hours=1))]
        for d in bad:
            with self.subTest(d), self.assertRaises(ValueError):
                D.validate(d, NOW)

    def test_summaries_say_what_it_does(self):
        cases = [(din('solvency', {'reserve_months': 6}), '6 months'),
                 (din('symbol_ban', {'symbols': ['DOGEUSDT']}), 'DOGEUSDT'),
                 (din('family_ban', {'families': ['breakout']}, 'floor', 'directional'), 'breakout'),
                 (din('long_hold', {'min_p_gain': 0.6, 'horizon_days': 365}), '60%'),
                 (din('cost_budget', {'monthly_usd': 300}), '$300'),
                 (din('note', {'text': 'Mind the gap'}, reason='Be careful'), 'Not enforced')]
        for d, want in cases:
            with self.subTest(d.type):
                self.assertIn(want, D.summary(d.type, d.scope_kind, d.scope_id, D.validate(d, NOW)))


class Store(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ta-ceo-')
        self.store = CeoStore(os.path.join(self.dir, 'ceo.sqlite3'))

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.dir, True)

    def test_issue_list_and_revoke_without_editing_in_place(self):
        v0 = self.store.version
        a = D.issue(self.store, din('solvency', {'reserve_months': 6}), NOW)
        b = D.issue(self.store, din('note', {'text': 'Hi'}, reason='Hello'), NOW + dt.timedelta(minutes=1))
        self.assertGreater(self.store.version, v0)
        Directive.model_validate(a)
        self.assertEqual((a['id'], a['active'], a['enforced'], a['revoked_at']), (1, True, True, None))
        self.assertFalse(b['enforced'])
        listed = D.listing(self.store, NOW + dt.timedelta(minutes=2))
        self.assertEqual([d['id'] for d in listed], [2, 1])  # most recent first
        before = self.store.db.execute('SELECT * FROM directives WHERE id = 1').fetchone()
        r = D.revoke(self.store, 1, NOW + dt.timedelta(hours=1))
        self.assertEqual((r['active'], r['revoked_at']), (False, NOW + dt.timedelta(hours=1)))
        after = self.store.db.execute('SELECT * FROM directives WHERE id = 1').fetchone()
        self.assertEqual(tuple(before), tuple(after))  # the directive row itself never changes
        self.assertIsNone(D.revoke(self.store, 99, NOW))
        again = D.revoke(self.store, 1, NOW + dt.timedelta(hours=2))
        self.assertEqual(again['revoked_at'], NOW + dt.timedelta(hours=1))  # a second revoke changes nothing

    def test_expired_directives_are_not_active(self):
        D.issue(self.store, din('note', {'text': 'x'}, expires_at=NOW + dt.timedelta(days=1)), NOW)
        self.assertTrue(D.listing(self.store, NOW)[0]['active'])
        self.assertFalse(D.listing(self.store, NOW + dt.timedelta(days=2))[0]['active'])

    def test_breaches_are_raised_once_and_cleared(self):
        D.issue(self.store, din('cost_budget', {'monthly_usd': 10}), NOW)
        raised, cleared = D.update_breaches(self.store, {(1, 'spend'): 'Token spend $12 is over the $10 budget.'}, NOW)
        self.assertEqual((len(raised), len(cleared)), (1, 0))
        raised, cleared = D.update_breaches(self.store, {(1, 'spend'): 'Token spend $13 is over.'}, NOW)
        self.assertEqual((len(raised), len(cleared)), (0, 0))
        later = NOW + dt.timedelta(days=1)
        raised, cleared = D.update_breaches(self.store, {}, later)
        self.assertEqual((len(raised), len(cleared)), (0, 1))
        bs = D.breaches(self.store)
        self.assertEqual(len(bs), 1)
        DirectiveBreach.model_validate(bs[0])
        self.assertEqual((bs[0]['directive_id'], bs[0]['cleared_at']), (1, later))
        self.assertEqual(D.open_breaches(self.store), [])


class PolicyTiming(unittest.TestCase):
    def policy(self, *ds):
        return D.Policy([dict(id=i + 1, type=d.type, scope_kind=d.scope_kind, scope_id=d.scope_id,
                              params=D.validate(d, NOW - dt.timedelta(days=365)), issued_at=t, revoked_at=r,
                              expires_at=d.expires_at)
                         for i, (d, t, r) in enumerate(ds)])

    def test_applies_from_the_next_close_only(self):
        ban = din('family_ban', {'families': ['trend']})
        p = self.policy((ban, dt.datetime(2026, 12, 10, 15, 0, tzinfo=UTC), None))
        # The close of 2026-12-09 was at 2026-12-10 00:00 UTC, before the directive: not barred.
        self.assertIsNone(p.barred('trend', ['BTCUSDT'], 'directional', 't', 's', dt.date(2026, 12, 9)))
        self.assertIsNotNone(p.barred('trend', ['BTCUSDT'], 'directional', 't', 's', dt.date(2026, 12, 10)))
        self.assertIsNone(p.barred('carry', ['BTCUSDT'], 'directional', 't', 's', dt.date(2026, 12, 10)))

    def test_revoked_and_scoped(self):
        ban = din('symbol_ban', {'symbols': ['BTCUSDT']}, 'floor', 'market_neutral')
        p = self.policy((ban, dt.datetime(2026, 12, 1, tzinfo=UTC), dt.datetime(2026, 12, 5, 12, tzinfo=UTC)))
        d = dt.date(2026, 12, 3)
        self.assertIsNotNone(p.barred('carry', ['BTCUSDT', 'ETHUSDT'], 'market_neutral', 't', 's', d))
        self.assertIsNone(p.barred('trend', ['BTCUSDT'], 'directional', 't', 's', d))
        self.assertIsNone(p.barred('carry', ['BTCUSDT'], 'market_neutral', 't', 's', dt.date(2026, 12, 6)))

    def test_drawdown_limit_tightens_never_loosens(self):
        t = dt.datetime(2026, 12, 1, tzinfo=UTC)
        p = self.policy((din('max_drawdown', {'limit': 0.1}), t, None),
                        (din('max_drawdown', {'limit': 0.5}, 'strategy', 's1'), t, None))
        self.assertEqual(p.drawdown_limit('directional', 's1', dt.date(2026, 11, 20), 0.2), 0.2)
        self.assertEqual(p.drawdown_limit('directional', 's1', dt.date(2026, 12, 2), 0.2), 0.1)
        self.assertEqual(D.Policy([]).drawdown_limit('directional', 's1', dt.date(2026, 12, 2), 0.2), 0.2)

    def test_the_key_changes_with_the_directives(self):
        a = D.Policy([], fixed_daily=1.0)
        self.assertEqual(a.key, D.Policy([], fixed_daily=1.0).key)
        self.assertNotEqual(a.key, D.Policy([], fixed_daily=2.0).key)


if __name__ == '__main__':
    unittest.main()
