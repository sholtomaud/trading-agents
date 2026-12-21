"""Architecture-level evolution: a room shifts its mix of method families toward the ones that work.

`[lab] family_selection = adaptive` replaces round-robin spawning: when an agent is retired or
graduates, the family of the agent that takes its place is drawn with weights that follow how well
each family's agents have done on the validation window, shrunk toward neutral while evidence is
thin, with a floor so no family is starved. Deterministic for a seed.
"""
import datetime as dt
import os
import tempfile
import unittest

import numpy as np

from tests.test_lab_rooms import Clock, fixture_settings
from trading_agents import config
from trading_agents.lab import evolve as E
from trading_agents.lab.agents import Agent
from trading_agents.lab.rooms import Lab, params_summary


def agent(i, family, best=None, state='idle'):
    return Agent(id=f'r1-{i:04d}', room_id='room-1', family=family, seed=i, state=state, best_validation=best)


class Weights(unittest.TestCase):
    FAMS = ('trend', 'neuro', 'breakout')

    def test_no_evidence_is_uniform(self):
        w = E.family_weights(self.FAMS, [], explore=0.2, temperature=0.5)
        self.assertEqual(set(w), set(self.FAMS))
        for f in self.FAMS:
            self.assertAlmostEqual(w[f], 1 / 3)

    def test_better_families_get_more_and_every_family_keeps_the_floor(self):
        ev = [agent(i, 'neuro', 1.5) for i in range(10)] + [agent(i + 10, 'trend', -0.5) for i in range(10)]
        w = E.family_weights(self.FAMS, ev, explore=0.2, temperature=0.5)
        self.assertAlmostEqual(sum(w.values()), 1.0)
        self.assertGreater(w['neuro'], w['breakout'])
        self.assertGreater(w['breakout'], w['trend'])      # no evidence sits between good and bad
        for f in self.FAMS:
            self.assertGreaterEqual(w[f], 0.2 / 3 - 1e-12)

    def test_one_lucky_agent_does_not_take_over(self):
        lucky = E.family_weights(self.FAMS, [agent(1, 'neuro', 3.0)], explore=0.2, temperature=0.5)
        many = E.family_weights(self.FAMS, [agent(i, 'neuro', 3.0) for i in range(20)], explore=0.2, temperature=0.5)
        self.assertLess(lucky['neuro'], many['neuro'])

    def test_graduates_count_for_more_and_unscored_agents_count_for_nothing(self):
        plain = [agent(i, 'neuro', 0.5) for i in range(5)]
        grads = [agent(i, 'neuro', 0.5, state='graduated') for i in range(5)]
        a = E.family_weights(self.FAMS, plain, explore=0.2, temperature=0.5)
        b = E.family_weights(self.FAMS, grads, explore=0.2, temperature=0.5)
        self.assertGreater(b['neuro'], a['neuro'])
        c = E.family_weights(self.FAMS, [agent(i, 'neuro') for i in range(5)], explore=0.2, temperature=0.5)
        self.assertAlmostEqual(c['neuro'], 1 / 3)

    def test_barred_families_get_nothing(self):
        w = E.family_weights(self.FAMS, [], explore=0.2, temperature=0.5, barred={'trend'})
        self.assertEqual(w['trend'], 0.0)
        self.assertAlmostEqual(w['neuro'] + w['breakout'], 1.0)
        self.assertEqual(E.family_weights(('trend',), [], explore=0.2, temperature=0.5, barred={'trend'}), {})

    def test_choose_is_deterministic_for_a_seed(self):
        w = {'trend': 0.1, 'neuro': 0.7, 'breakout': 0.2}
        a = [E.choose(w, np.random.default_rng([5, i])) for i in range(200)]
        b = [E.choose(w, np.random.default_rng([5, i])) for i in range(200)]
        self.assertEqual(a, b)
        self.assertGreater(a.count('neuro'), a.count('breakout'))
        self.assertGreater(a.count('breakout'), a.count('trend'))


class Config(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'c.ini')
            with open(path, 'w') as f:
                f.write(text)
            return config.load(path)

    def test_defaults_keep_round_robin(self):
        lab = config.LabSettings()
        self.assertEqual((lab.family_selection, lab.family_explore, lab.family_temperature), ('round_robin', 0.2, 0.5))

    def test_neuro_is_a_known_family_and_adaptive_parses(self):
        s = self.load('[lab]\nroom_families = neuro, trend; carry\nfamily_selection = adaptive\n'
                      'family_explore = 0.3\nfamily_temperature = 0.25\n')
        self.assertEqual(s.lab.room_families, (('neuro', 'trend'), ('carry',)))
        self.assertEqual((s.lab.family_selection, s.lab.family_explore, s.lab.family_temperature),
                         ('adaptive', 0.3, 0.25))

    def test_bad_values_are_refused(self):
        for text in ('family_selection = random', 'family_explore = 1.5', 'family_explore = -0.1',
                     'family_temperature = 0'):
            with self.assertRaises(ValueError, msg=text):
                self.load(f'[lab]\n{text}\n')


class Summary(unittest.TestCase):
    def test_a_network_is_summarised_by_its_size(self):
        net = dict(nodes=[[7, 1.0, 0.0], [8, 0.5, 0.1]], conns=[[0, 8, 1.0, True], [8, 7, 0.5, True], [0, 7, 0.2, False]])
        line = params_summary(dict(interval='1h', net=net))
        self.assertIn('net: 1 hidden, 2 links', line)


class AdaptiveRoom(unittest.TestCase):
    def lab(self, d, **kw):
        lab = Lab(fixture_settings(d, room_families=(('velez_gate', 'trend'),), agents_per_room=4,
                                   family_selection='adaptive', **kw), clock=Clock())
        lab.setup()
        return lab

    def test_replacements_follow_the_better_family_and_are_deterministic(self):
        runs = []
        for _ in range(2):
            with tempfile.TemporaryDirectory() as d:
                lab = self.lab(d)
                for a in lab.store.agents():
                    a.best_validation = 2.0 if a.family == 'velez_gate' else -1.0
                    lab.store.save(a)
                for i in range(12):
                    lab.store.add(Agent(id=f'x-{i}', room_id='room-1', family='velez_gate', seed=i,
                                        best_validation=2.0, state='retired'))
                room = lab.rooms()[0]
                spawned = [lab._spawn(room, '2026-12-16T09:00:00Z').family for _ in range(60)]
                runs.append(spawned)
                lab.close()
        self.assertEqual(runs[0], runs[1])
        self.assertGreater(runs[0].count('velez_gate'), 2 * runs[0].count('trend'))
        self.assertGreater(runs[0].count('trend'), 0)          # the floor keeps exploring

    def test_round_robin_is_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            lab = Lab(fixture_settings(d, room_families=(('velez_gate', 'trend'),), agents_per_room=4), clock=Clock())
            lab.setup()
            self.assertEqual([a.family for a in lab.store.agents()], ['velez_gate', 'trend', 'velez_gate', 'trend'])
            lab.close()


if __name__ == '__main__':
    unittest.main()
