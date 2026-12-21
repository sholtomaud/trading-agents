"""The event log covers the fund, not only the seed trials (issue #10).

The owner saw nothing in Events after a daily close because only the seed trials wrote to it.
The strategy pool now writes what it decides: a graduate joining a floor, a strategy ranking, going
on probation or retiring, a trader rebalancing, a supervisor re-splitting capital and the bots
tuning the gate. Each is written once (a restarted server does not repeat it), dated at the close
it happened, and only from a week before the first announcement onwards.
"""
import datetime as dt

from fastapi.testclient import TestClient

from tests.test_fund_api import NOW, Base, FakeLab, graduate
from trading_agents import config
from trading_agents.models import Event

KINDS = {'strategy_joined', 'strategy_ranked', 'strategy_probation', 'strategy_retired', 'rebalanced',
         'capital_split', 'gate_tuned'}


class FundEvents(Base):
    def ready(self, **kw):
        lab = FakeLab([graduate()])
        app = self.app(lab=lab, market='fixtures', fund=config.FundSettings(min_days=5), **kw)
        svc = app.state.ctx.fund
        svc.sync()
        svc.replay_inline(svc.due())
        return app, svc

    def test_what_the_pool_decided_becomes_events(self):
        app, svc = self.ready()
        pending = svc.pending_events()
        kinds = {p['kind'] for p in pending}
        self.assertLessEqual(kinds, KINDS)
        self.assertIn('strategy_joined', kinds)
        self.assertIn('strategy_ranked', kinds)
        self.assertIn('rebalanced', kinds)
        self.assertIn('capital_split', kinds)
        joined = [p for p in pending if p['kind'] == 'strategy_joined']
        self.assertEqual(len(joined), 1)   # the graduate; seeds are the starting pool, not news
        self.assertIn('trend · r1-0001', joined[0]['message'])
        self.assertIn('Directional', joined[0]['message'])
        self.assertIn('480 trials', joined[0]['message'])
        rebal = next(p for p in pending if p['kind'] == 'rebalanced')
        self.assertRegex(rebal['message'], r'^Directional \w')
        # Oldest first, each dated at the close it happened, none after now.
        ts = [p['ts'] for p in pending]
        self.assertEqual(ts, sorted(ts))
        self.assertTrue(all(t <= NOW for t in ts))

    def test_written_once_with_a_seq_and_served_by_the_log(self):
        app, svc = self.ready()
        n = len(svc.pending_events())
        self.assertGreater(n, 0)
        events = svc.announce()
        self.assertEqual(len(events), n)
        self.assertEqual(svc.pending_events(), [])
        self.assertEqual(svc.announce(), [])
        seqs = [e.seq for e in events]
        self.assertEqual(seqs, sorted(seqs))
        served = [Event.model_validate(e) for e in TestClient(app).get('/api/events?limit=1000').json()]
        self.assertEqual({e.kind for e in served} & KINDS, {e.kind for e in events})
        # A restarted server on the same data repeats nothing.
        again = self.app(lab=FakeLab([graduate()]), market='fixtures', fund=config.FundSettings(min_days=5))
        again.state.ctx.fund.sync()
        self.assertEqual(again.state.ctx.fund.pending_events(), [])

    def test_gate_tuning_is_an_event(self):
        app, svc = self.ready()
        svc.announce()
        svc._set('gate_min_sharpe', 1.1, 'floor_supervisor', 'Nothing has graduated for 14 days.', NOW)
        pending = svc.pending_events()
        self.assertEqual([p['kind'] for p in pending], ['gate_tuned'])
        self.assertIn('1.00 to 1.10', pending[0]['message'])
        self.assertIn('Nothing has graduated', pending[0]['message'])

    def test_backfill_counts_back_from_the_latest_complete_day_not_the_clock(self):
        app, svc = self.ready()
        svc.clock = lambda: NOW + dt.timedelta(days=30)
        pending = svc.pending_events()
        self.assertTrue(pending)
        self.assertGreaterEqual(min(p['ts'] for p in pending), dt.datetime(2026, 12, 9, tzinfo=dt.timezone.utc))

    def test_no_backfill_logs_only_what_comes_next(self):
        lab = FakeLab([graduate(created='2026-12-10T08:00:00+00:00')])
        app = self.app(lab=lab, market='fixtures', fund=config.FundSettings(min_days=5, events_backfill_days=0))
        svc = app.state.ctx.fund
        svc.sync()
        svc.replay_inline(svc.due())
        self.assertEqual(svc.pending_events(), [])
