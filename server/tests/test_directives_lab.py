"""family_ban in the lab: the room manager stops scheduling and spawning a banned family from the moment
the directive is in force (docs/ceo-plan.md, work package 20)."""
import datetime as dt
import shutil
import tempfile
import unittest

from trading_agents.lab.rooms import Lab

from tests.test_lab_rooms import Clock, fixture_settings


class FamilyBan(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ta-ban-')

    def tearDown(self):
        shutil.rmtree(self.dir, True)

    def lab(self, barred):
        lab = Lab(fixture_settings(self.dir, room_families=(('velez_gate', 'trend'),)), clock=Clock())
        lab.setup()
        lab.barred = barred  # issued after the rooms were set up
        return lab

    def test_no_generation_is_scheduled_for_a_banned_family(self):
        seen = []

        def barred(room, floor, family, at):
            seen.append((room, floor, family))
            return family == 'trend'

        lab = self.lab(barred)
        try:
            lab.tick()
            agents = lab.store.agents()
            self.assertEqual({a.family for a in agents}, {'velez_gate', 'trend'})
            for a in agents:
                self.assertEqual(a.state, 'searching' if a.family == 'velez_gate' else 'idle', a.id)
                self.assertEqual(a.job_id is None, a.family == 'trend')
            self.assertIn(('room-1', 'directional', 'trend'), seen)
        finally:
            lab.close()

    def test_a_replacement_agent_skips_a_banned_family(self):
        lab = self.lab(lambda room, floor, family, at: family == 'trend')
        try:
            room = lab.rooms()[0]
            now = lab.clock().isoformat()
            kids = [lab._spawn(room, now) for _ in range(4)]
            self.assertEqual({a.family for a in kids if a is not None}, {'velez_gate'})
            lab.barred = lambda room, floor, family, at: True
            self.assertIsNone(lab._spawn(room, now))
        finally:
            lab.close()

    def test_without_a_ban_nothing_changes(self):
        lab = self.lab(None)
        try:
            lab.tick()
            self.assertTrue(all(a.state == 'searching' for a in lab.store.agents()))
        finally:
            lab.close()


if __name__ == '__main__':
    unittest.main()
