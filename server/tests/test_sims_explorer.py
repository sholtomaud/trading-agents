"""Explorers in the simulations: they train in a room of their own, and a simulated lab gains no rooms by itself."""
import dataclasses
import unittest

from tests.sim_fixtures import history
from trading_agents import config
from trading_agents.sims import training


class ExplorersTrain(unittest.TestCase):
    def settings(self, n):
        return config.Settings(lab=dataclasses.replace(config.LabSettings(), rooms=1, room_families=(('trend',),), explorer_rooms=n))

    def test_a_room_of_their_own(self):
        self.assertEqual(training.rooms_of(self.settings(0)), [('trend',)])
        self.assertEqual(training.rooms_of(self.settings(1)), [('trend',), ('explorer',)])

    def test_they_learn_on_the_recorded_hours(self):
        h = history(days=400)
        out = training.train(h, self.settings(1), room=1, group=0, agents=3, generations=2, seed=1)
        self.assertEqual({a['family'] for a in out['agents']}, {'explorer'})
        self.assertEqual(len([a for a in out['agents'] if a['outcome'] != 'replaced']), 3)
        self.assertGreater(out['tried'], 0)


if __name__ == '__main__':
    unittest.main()
