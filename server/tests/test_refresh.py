"""Work package 2: refreshing the store from the market with the vendored engines.

The expensive part (replaying the engines twice) is shared: see helpers.refreshed_store().
"""
import asyncio
import datetime as dt
import json
import os
import tempfile
import unittest

from trading_agents import market as M
from trading_agents import store as S
from trading_agents.refresh import Refresher, RefreshResult

from tests.helpers import D14, D15, GOLDEN, NOW, TRIAL_IDS, Counter, copy_store, dump, refreshed_store


def golden(tid):
    with open(os.path.join(GOLDEN, f'forward_{tid}.json'), 'rb') as f:
        raw = f.read()
    return raw, json.loads(raw)


class FromFixtures(unittest.TestCase):
    """Archive ends 2026-12-14, then 2026-12-15: the stored trials end up equal to the golden files."""

    @classmethod
    def setUpClass(cls):
        cls.path, cls.first, cls.second = refreshed_store()
        cls.store = S.Store(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.store.close()

    def test_runs_are_the_golden_files_byte_for_byte(self):
        for tid in TRIAL_IDS:
            with self.subTest(tid):
                self.assertEqual(self.store.run_bytes(tid), golden(tid)[0])

    def test_marks_are_the_golden_equity_and_benchmark(self):
        for tid in TRIAL_IDS:
            with self.subTest(tid):
                run = golden(tid)[1]
                bench = dict(run['benchmark']['equity'])
                marks = self.store.marks(tid)
                self.assertEqual([[m.date.isoformat(), m.equity] for m in marks], run['equity'])
                self.assertEqual([m.benchmark for m in marks], [bench[d] for d, _ in run['equity']])

    def test_trades_are_the_golden_trades(self):
        for tid in TRIAL_IDS:
            with self.subTest(tid):
                stored = self.store.stored_trades(tid)
                self.assertEqual([stored[i] for i in sorted(stored)], golden(tid)[1]['trades'])
                self.assertEqual([t.index for t in self.store.trades(tid)], list(range(len(stored))))

    def test_meta(self):
        self.assertEqual(self.store.data_as_of(), D15)
        self.assertEqual(self.store.meta('refreshed_at'), NOW.isoformat())

    def test_one_more_day_appends_exactly_one_mark_per_trial(self):
        r = self.second
        self.assertTrue(r.refreshed)
        self.assertEqual(r.data_as_of, D15)
        self.assertEqual(sorted((m.trial_id, m.date) for m in r.marks), [(t, D15) for t in TRIAL_IDS])
        for m in r.marks:
            self.assertEqual(m.equity, golden(m.trial_id)[1]['equity'][-1][1])
        self.assertEqual([e.kind for e in r.events if e.kind == 'day_closed'], ['day_closed'] * 3)
        self.assertNotIn('trial_started', {e.kind for e in r.events})

    def test_first_refresh_starts_every_trial(self):
        r = self.first
        self.assertEqual(r.data_as_of, D14)
        started = sorted(e.trial_id for e in r.events if e.kind == 'trial_started')
        self.assertEqual(started, TRIAL_IDS)
        closed = sorted((e.trial_id, e.message) for e in r.events if e.kind == 'day_closed')
        self.assertEqual([c[0] for c in closed], TRIAL_IDS)  # only the latest day on the first import
        self.assertTrue(all('2026-12-14' in c[1] for c in closed))
        self.assertEqual(sorted(t.id for t in r.trials), TRIAL_IDS)
        n_marks = {tid: len(golden(tid)[1]['equity']) - 1 for tid in TRIAL_IDS}
        for tid in TRIAL_IDS:
            self.assertEqual(len([m for m in r.marks if m.trial_id == tid]), n_marks[tid], tid)

    def test_events_are_numbered_by_next_seq_and_stored(self):
        seqs = [e.seq for e in self.first.events + self.second.events]
        self.assertEqual(seqs, list(range(1, len(seqs) + 1)))
        self.assertEqual([e.seq for e in self.store.events()], seqs)
        self.assertEqual(self.store.max_seq(), seqs[-1])

    def test_trade_events_match_the_trades(self):
        opened = [e for e in self.first.events + self.second.events if e.kind == 'position_opened']
        n = sum(len(golden(t)[1]['trades']) for t in TRIAL_IDS)
        self.assertEqual(len(opened), n)
        all_trades = self.first.trades + self.second.trades
        self.assertEqual(len({(t.trial_id, t.index) for t in all_trades}), n)
        for t in self.first.opened + self.second.opened:
            self.assertIn(t, all_trades)
        for t in self.first.closed + self.second.closed:
            self.assertIsNotNone(t.exit_time)

    def test_messages_list_what_to_broadcast(self):
        types = [m[0] for m in self.second.messages()]
        self.assertEqual(types.count('mark'), 3)
        self.assertEqual(types.count('event'), len(self.second.events))
        # Events first: their seqs were taken from the Hub, so they go out before anything else takes one.
        order = {'event': 0, 'mark': 1, 'trade': 2, 'trial': 3}
        self.assertEqual([m[1].seq for m in self.second.messages() if m[0] == 'event'],
                         [e.seq for e in self.second.events])
        self.assertEqual(types, sorted(types, key=order.__getitem__))


class Idempotent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = copy_store(self.tmp.name)
        self.store = S.Store(self.path)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def refresher(self, market, **kw):
        return Refresher(self.store, market, next_seq=Counter(self.store.max_seq()), clock=lambda: NOW, **kw)

    def test_a_second_refresh_with_no_new_data_changes_nothing(self):
        before = dump(self.path)
        r = self.refresher(M.FixtureMarket()).refresh()
        self.assertFalse(r.changed)
        self.assertFalse(r.refreshed)
        self.assertEqual((r.marks, r.events, r.trades, r.trials), ([], [], [], []))
        self.assertEqual(dump(self.path), before)

    def test_a_forced_replay_of_the_same_day_changes_nothing(self):
        before = dump(self.path)
        r = self.refresher(M.FixtureMarket()).refresh(force=True)
        self.assertTrue(r.refreshed)
        self.assertFalse(r.changed)
        self.assertEqual(dump(self.path), before)

    def test_a_failed_download_is_data_late_and_keeps_the_marks(self):
        class Broken(M.FixtureMarket):
            def latest_day(self):
                return D15 + dt.timedelta(days=1)

            def load(self, day):
                raise M.MarketError('data.binance.vision: connection reset')

        marks = {t: self.store.marks(t) for t in TRIAL_IDS}
        runs = {t: self.store.run_bytes(t) for t in TRIAL_IDS}
        r = self.refresher(Broken()).refresh()
        self.assertEqual([e.kind for e in r.events], ['data_late'])
        self.assertIn('connection reset', r.error)
        self.assertIsNone(r.events[0].trial_id)
        self.assertEqual(r.events[0].seq, self.store.max_seq())
        self.assertEqual((r.marks, r.trades, r.trials), ([], [], []))
        self.assertEqual({t: self.store.marks(t) for t in TRIAL_IDS}, marks)
        self.assertEqual({t: self.store.run_bytes(t) for t in TRIAL_IDS}, runs)
        self.assertEqual(self.store.data_as_of(), D15)
        # The next hourly check fails the same way: no second event for the same day.
        again = self.refresher(Broken()).refresh()
        self.assertEqual(again.events, [])

    def test_an_unreachable_archive_is_data_late(self):
        class Unreachable(M.FixtureMarket):
            def latest_day(self):
                raise M.MarketError('timed out')

        r = self.refresher(Unreachable()).refresh()
        self.assertEqual([e.kind for e in r.events], ['data_late'])

    def test_an_overdue_day_is_data_late(self):
        later = dt.datetime(2026, 12, 17, 15, 0, tzinfo=dt.timezone.utc)  # 2026-12-16 not out 15 h after it ended
        r = Refresher(self.store, M.FixtureMarket(), next_seq=Counter(self.store.max_seq()), clock=lambda: later).refresh()
        self.assertEqual([e.kind for e in r.events], ['data_late'])
        self.assertIn('2026-12-16', r.events[0].message)
        self.assertEqual(self.store.data_as_of(), D15)

    def test_not_late_within_the_grace_period(self):
        early = dt.datetime(2026, 12, 17, 2, 0, tzinfo=dt.timezone.utc)
        r = Refresher(self.store, M.FixtureMarket(), next_seq=Counter(self.store.max_seq()), clock=lambda: early).refresh()
        self.assertEqual(r.events, [])

    def test_published_funding_re_marks_past_days(self):
        """Binance publishes the month: the replay revises carry's past marks without a new day."""
        class Published(M.FixtureMarket):
            def load(self, day):
                data = super().load(day)
                for s in data.carry.values():
                    for d, (v, _est) in list(s['fund'].items()):
                        if d <= '2026-12-10':
                            s['fund'][d] = [v + 0.0002, False]
                return data

        r = self.refresher(Published()).refresh(force=True)
        self.assertEqual(r.marks, [])
        revised = [m for m in r.revised_marks if m.trial_id == 'carry_btc_eth']
        self.assertGreater(len(revised), 0)
        self.assertEqual({m.trial_id for m in r.revised_marks}, {'carry_btc_eth'})
        self.assertEqual([t.id for t in r.trials], ['carry_btc_eth'])
        self.assertEqual([e.kind for e in r.events], ['funding_published'])
        stored = {m.date: m.equity for m in self.store.marks('carry_btc_eth')}
        for m in revised:
            self.assertEqual(stored[m.date], m.equity)
        self.assertEqual(r.trials[0].equity[-1][1], self.store.marks('carry_btc_eth')[-1].equity)


class ScheduleLoop(unittest.TestCase):
    def test_run_forever_checks_on_a_schedule_and_sets_next_refresh_at(self):
        class Ctx:
            next_refresh_at = None

            class hub:
                seq = 0

                @classmethod
                def next_seq(cls):
                    cls.seq += 1
                    return cls.seq

        class CountingMarket(M.FixtureMarket):
            checks = 0

            def latest_day(self):
                CountingMarket.checks += 1
                return None

        with tempfile.TemporaryDirectory() as d:
            store = S.Store(os.path.join(d, 's.sqlite3'))
            results = []
            r = Refresher(store, CountingMarket(), clock=lambda: NOW, interval=0.01, on_result=results.append)

            async def main():
                task = asyncio.create_task(r.run_forever(Ctx))
                await asyncio.sleep(0.2)
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

            asyncio.run(main())
            store.close()
        self.assertGreaterEqual(CountingMarket.checks, 3)
        self.assertEqual(Ctx.next_refresh_at, NOW + dt.timedelta(seconds=0.01))
        self.assertTrue(all(isinstance(x, RefreshResult) for x in results))
        self.assertEqual(r.next_seq, Ctx.hub.next_seq)


if __name__ == '__main__':
    unittest.main()
