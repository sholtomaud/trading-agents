"""Rooms of explorers: a lab gains them at its next start, as it does minute rooms."""
import dataclasses
import os
import tempfile
import unittest

from tests.test_lab_rooms import Clock, fixture_settings
from trading_agents import config
from trading_agents.lab.rooms import Lab


class ExplorerRooms(unittest.TestCase):
    SYMBOLS = ('BTCUSDT', 'ETHUSDT', 'SOLUSDT')

    def rooms(self, d, market='archive', **lab):
        s = fixture_settings(d, rooms=2, room_families=(('velez_gate',), ('breakout',)), symbols=self.SYMBOLS,
                             symbols_per_room=2, agents_per_room=3, **lab)
        x = Lab(dataclasses.replace(s, market=market), clock=Clock())
        try:
            x.setup()
            x.setup()
            return x.rooms(), [(a.id, a.room_id, a.family) for a in x.store.agents()]
        finally:
            x.close()

    def test_on_by_default_in_the_ini_and_checked(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'c.ini')
            for text, want in (('', 1), ('[lab]\nexplorer_rooms = 0\n', 0)):
                with open(p, 'w', encoding='utf-8') as f:
                    f.write(text)
                self.assertEqual(config.load(p).lab.explorer_rooms, want)
            with open(p, 'w', encoding='utf-8') as f:
                f.write('[lab]\nexplorer_rooms = -1\n')
            with self.assertRaisesRegex(ValueError, 'explorer_rooms'):
                config.load(p)

    def test_a_running_lab_gains_the_room_and_keeps_the_rest(self):
        with tempfile.TemporaryDirectory() as d:
            rooms, agents = self.rooms(d, minute_rooms=1)
            after, more = self.rooms(d, minute_rooms=1, explorer_rooms=1)
        self.assertEqual(after[:3], rooms)
        self.assertEqual((after[3]['families'], after[3]['universe']), (('explorer',), self.SYMBOLS[:2]))
        self.assertEqual([a for a in more if a[1] != 'room-4'], agents)
        self.assertEqual([a[2] for a in more if a[1] == 'room-4'], ['explorer'] * 3)

    def test_the_recorded_market_has_none(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(len(self.rooms(d, market='fixtures', explorer_rooms=1)[0]), 2)


if __name__ == '__main__':
    unittest.main()
