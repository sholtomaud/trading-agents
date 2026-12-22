"""Work package 2: the SQLite store keeps runs verbatim, daily marks, trades, events and meta."""
import datetime as dt
import os
import sqlite3
import tempfile
import unittest

from trading_agents import store as S
from trading_agents.models import Event

from tests.helpers import GOLDEN, TRIAL_IDS


def golden_bytes(tid):
    with open(os.path.join(GOLDEN, f'forward_{tid}.json'), 'rb') as f:
        return f.read()


class Store(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, 'nested', 'store.sqlite3')
        self.store = S.Store(self.path)

    def tearDown(self):
        self.store.close()
        self.dir.cleanup()

    def test_schema_is_created_and_versioned(self):
        con = sqlite3.connect(self.path)
        try:
            self.assertEqual(con.execute('PRAGMA user_version').fetchone()[0], S.SCHEMA_VERSION)
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        finally:
            con.close()
        self.assertTrue({'meta', 'trials', 'marks', 'trades', 'events'} <= tables)

    def test_a_newer_schema_is_refused(self):
        self.store.close()
        con = sqlite3.connect(self.path)
        con.execute(f'PRAGMA user_version = {S.SCHEMA_VERSION + 1}')
        con.close()
        with self.assertRaises(RuntimeError):
            S.Store(self.path)
        self.store = S.Store(os.path.join(self.dir.name, 'other.sqlite3'))

    def test_empty_store_lists_waiting_trials(self):
        self.assertEqual(self.store.trial_ids(), TRIAL_IDS)
        t = self.store.trial('trend_1d')
        self.assertEqual((t.status, t.equity, t.trade_count), ('waiting', [], 0))
        self.assertIsNone(self.store.run_bytes('trend_1d'))
        self.assertIsNone(self.store.trial('nope'))
        self.assertIsNone(self.store.data_as_of())
        self.assertEqual((self.store.events(), self.store.max_seq()), ([], 0))
        self.assertEqual(sorted(c.id for c in self.store.candidates()), TRIAL_IDS)

    def test_run_marks_and_trades_round_trip(self):
        raw = golden_bytes('hourly_5x')
        with self.store.transaction():
            self.store.put_run('hourly_5x', raw)
            self.store.put_marks('hourly_5x', [S.Mark(dt.date(2026, 12, 2), 10000.0, 9844.66)])
            self.store.put_trade('hourly_5x', 0, {'side': 'long', 'entry_time': '2026-12-03T00:00:00Z'})
            self.store.set_meta('data_as_of', '2026-12-15')
        self.assertEqual(self.store.run_bytes('hourly_5x'), raw)
        self.assertEqual(self.store.marks('hourly_5x'), [S.Mark(dt.date(2026, 12, 2), 10000.0, 9844.66)])
        self.assertEqual(self.store.stored_trades('hourly_5x'),
                         {0: {'side': 'long', 'entry_time': '2026-12-03T00:00:00Z'}})
        self.assertEqual(self.store.data_as_of(), dt.date(2026, 12, 15))
        self.assertEqual(self.store.trial('hourly_5x').status, 'running')
        self.assertTrue(self.store.has_trial('hourly_5x'))
        self.assertFalse(self.store.has_trial('trend_1d'))

    def test_events_keep_their_seq(self):
        ts = dt.datetime(2026, 12, 16, tzinfo=dt.timezone.utc)
        with self.store.transaction():
            self.store.add_event(Event(seq=7, ts=ts, kind='data_late', trial_id=None, message='Late.'))
            self.store.add_event(Event(seq=9, ts=ts, kind='day_closed', trial_id='trend_1d', message='Marked.'))
        self.assertEqual([(e.seq, e.kind, e.trial_id) for e in self.store.events()],
                         [(7, 'data_late', None), (9, 'day_closed', 'trend_1d')])
        self.assertEqual(self.store.max_seq(), 9)

    def test_a_failed_transaction_writes_nothing(self):
        with self.assertRaises(ValueError):
            with self.store.transaction():
                self.store.put_run('trend_1d', golden_bytes('trend_1d'))
                raise ValueError('boom')
        self.assertIsNone(self.store.run_bytes('trend_1d'))

    def test_state_survives_reopening(self):
        with self.store.transaction():
            self.store.put_run('trend_1d', golden_bytes('trend_1d'))
        self.store.close()
        self.store = S.Store(self.path)
        self.assertEqual(self.store.run_bytes('trend_1d'), golden_bytes('trend_1d'))


if __name__ == '__main__':
    unittest.main()
