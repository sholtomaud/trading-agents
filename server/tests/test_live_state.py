"""SQLite state for the incremental engines: exact float round-trip, one table per engine."""
import math
import os
import sqlite3
import tempfile
import unittest

from trading_agents.live import state
from trading_agents.live.state import LiveStore, dumps, loads


class StateJson(unittest.TestCase):
    def test_floats_round_trip_exactly(self):
        values = [0.1 + 0.2, 1e-300, 5e-324, 1.7976931348623157e308, -0.0, 46689.86000000001,
                  float.fromhex('0x1.fffffffffffffp-1'), 10000.0 * 1.0000000000000002]
        back = loads(dumps({'v': values}))['v']
        for a, b in zip(values, back):
            self.assertEqual(a.hex(), b.hex())

    def test_non_finite_floats_round_trip(self):
        back = loads(dumps({'v': [math.inf, -math.inf, math.nan]}))['v']
        self.assertEqual(back[:2], [math.inf, -math.inf])
        self.assertTrue(math.isnan(back[2]))

    def test_numpy_scalars_are_stored_as_plain_floats(self):
        import numpy as np
        back = loads(dumps({'v': np.float64(0.1) * 3, 'i': np.int64(3)}))
        self.assertIs(type(back['v']), float)
        self.assertEqual(back['v'], 0.1 * 3)
        self.assertEqual(back['i'], 3)


class _Dummy:
    engine = 'trend'

    def __init__(self, trial_id, x):
        self.trial_id, self.x = trial_id, x

    def to_state(self):
        return {'trial_id': self.trial_id, 'x': self.x}


class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, 'live.sqlite')

    def tearDown(self):
        self.tmp.cleanup()

    def test_one_table_per_engine(self):
        with LiveStore(self.path):
            pass
        names = {r[0] for r in sqlite3.connect(self.path).execute("select name from sqlite_master where type='table'")}
        self.assertTrue({'live_velez_gate', 'live_trend', 'live_carry'} <= names)

    def test_state_survives_reopen(self):
        with LiveStore(self.path) as s:
            s.save_state('trend', 'trend_1d', {'eq': 0.1 + 0.2, 'n': 3})
        with LiveStore(self.path) as s:
            self.assertEqual(s.load_state('trend', 'trend_1d'), {'eq': 0.1 + 0.2, 'n': 3})
            self.assertIsNone(s.load_state('trend', 'nope'))
            self.assertIsNone(s.load_state('carry', 'trend_1d'))

    def test_save_replaces(self):
        with LiveStore(self.path) as s:
            s.save_state('carry', 'c', {'n': 1})
            s.save_state('carry', 'c', {'n': 2})
            self.assertEqual(s.load_state('carry', 'c'), {'n': 2})
            self.assertEqual(s.trial_ids('carry'), ['c'])

    def test_unknown_engine_is_refused(self):
        with LiveStore(self.path) as s, self.assertRaises(ValueError):
            s.save_state('neat', 'x', {})

    def test_save_and_load_a_stepper(self):
        with LiveStore(self.path) as s:
            s.save(_Dummy('trend_1d', [1.5]))
            self.assertEqual(s.load_state('trend', 'trend_1d'), {'trial_id': 'trend_1d', 'x': [1.5]})

    def test_schema_version_is_checked(self):
        with LiveStore(self.path) as s:
            s.save_state('trend', 't', {'n': 1})
            s.conn.execute('update live_trend set version = ?', (state.STATE_VERSION + 1,))
            with self.assertRaises(ValueError):
                s.load_state('trend', 't')


if __name__ == '__main__':
    unittest.main()
