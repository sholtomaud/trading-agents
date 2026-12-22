"""A complexity cost on evolved networks, and family weights from typical rather than best validation.

`[lab] complexity_cost` is subtracted from a candidate's selection fitness per unit of
`Method.size(params)` (hidden nodes plus links switched on for `neuro`, 0 for the fixed families),
so a bigger network has to earn its place. `[lab] family_evidence = median` makes adaptive family
selection score each agent by the median of its generations' validation Sharpes instead of the best
one: the best of many looks grows with the number of looks, the median does not.
"""
import os
import tempfile
import unittest

import numpy as np

from tests.test_lab_rooms import Clock, fixture_settings
from trading_agents import config
from trading_agents.lab import evolve as E
from trading_agents.lab import methods, work
from trading_agents.lab.agents import Agent, tidy
from trading_agents.lab.methods import neuro as N
from trading_agents.lab.rooms import Lab


def load(text):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'c.ini')
        with open(path, 'w') as f:
            f.write(text)
        return config.load(path)


class Size(unittest.TestCase):
    def test_fixed_families_have_no_size(self):
        for fam in ('trend', 'mean_reversion', 'breakout', 'velez_gate', 'carry'):
            m = methods.get(fam)
            self.assertEqual(m.size(tidy(m.sample(np.random.default_rng(0)))), 0, fam)

    def test_a_network_is_its_hidden_nodes_and_live_links(self):
        m = methods.get('neuro')
        p = tidy(m.sample(np.random.default_rng(1)))
        rng = np.random.default_rng(2)
        for _ in range(60):
            p = tidy(m.mutate(p, rng, strength=2.0))
        self.assertEqual(m.size(p), sum(N.complexity(p)))
        self.assertGreater(m.size(p), 0)


class Config(unittest.TestCase):
    def test_defaults(self):
        lab = config.LabSettings()
        self.assertEqual((lab.complexity_cost, lab.family_evidence), (0.02, 'median'))

    def test_parse_and_refuse(self):
        s = load('[lab]\ncomplexity_cost = 0.1\nfamily_evidence = best\n')
        self.assertEqual((s.lab.complexity_cost, s.lab.family_evidence), (0.1, 'best'))
        for text in ('complexity_cost = -0.01', 'family_evidence = mean'):
            with self.assertRaises(ValueError, msg=text):
                load(f'[lab]\n{text}\n')


class Fitness(unittest.TestCase):
    def test_generation_charges_size_against_fitness(self):
        calls = {}

        def fake_evaluate(family, universe, candidates, windows, data, costs=None, equity=False):
            calls.setdefault('n', 0)
            calls['n'] += 1
            # Every candidate: the same train Sharpe and behaviour, so only the cost can separate them.
            ev = {'metrics': {'sharpe': 1.0}, 'behaviour': [0.5, 0.5, 0.5, 0.5]}
            return {'code_hash': 'x', 'results': [{'evals': {w[0]: ev for w in windows}} for _ in candidates]}

        m = methods.get('neuro')
        small = tidy(m.sample(np.random.default_rng(3)))
        big = dict(small, net=N.add_node(N.add_node(small['net'], 0), 0))
        orig = work.evaluate
        work.evaluate = fake_evaluate
        try:
            out = work.generation('neuro', ['BTCUSDT'], [big, small], ['train', '2024-01-01', '2024-02-01'],
                                  ['validation', '2024-02-01', '2024-03-01'], {}, [], 4, 0.0, complexity_cost=0.05)
        finally:
            work.evaluate = orig
        self.assertEqual(out['selected'], 1)
        s_big, s_small = out['results'][0]['score'], out['results'][1]['score']
        self.assertAlmostEqual(s_small - s_big, 0.05 * (m.size(big) - m.size(small)))
        self.assertAlmostEqual(s_small, 1.0 - 0.05 * m.size(small))


class Evidence(unittest.TestCase):
    def test_median_scores_override_best(self):
        agents = [Agent(id=f'a{i}', room_id='room-1', family='neuro', seed=i, best_validation=3.0) for i in range(10)]
        agents += [Agent(id=f'b{i}', room_id='room-1', family='trend', seed=i, best_validation=1.0) for i in range(10)]
        by_best = E.family_weights(('neuro', 'trend'), agents, explore=0.2, temperature=0.5)
        typical = {a.id: (0.0 if a.family == 'neuro' else 1.0) for a in agents}
        by_median = E.family_weights(('neuro', 'trend'), agents, explore=0.2, temperature=0.5, scores=typical)
        self.assertGreater(by_best['neuro'], by_best['trend'])
        self.assertLess(by_median['neuro'], by_median['trend'])

    def test_an_agent_missing_from_scores_counts_by_its_best(self):
        a = Agent(id='a', room_id='room-1', family='neuro', seed=1, best_validation=2.0)
        w1 = E.family_weights(('neuro', 'trend'), [a], explore=0.2, temperature=0.5, scores={})
        w2 = E.family_weights(('neuro', 'trend'), [a], explore=0.2, temperature=0.5)
        self.assertEqual(w1, w2)

    def test_the_room_uses_the_median_of_each_agents_curve(self):
        with tempfile.TemporaryDirectory() as d:
            lab = Lab(fixture_settings(d, room_families=(('velez_gate', 'trend'),), agents_per_room=2,
                                       family_selection='adaptive'), clock=Clock())
            lab.setup()
            lab.run_inline(3)
            scores = lab.typical_validation(lab.rooms()[0])
            for a in lab.store.agents():
                vals = [g['validation'] for g in lab.store.curve(a.id) if g['validation'] is not None]
                if vals:
                    self.assertAlmostEqual(scores[a.id], float(np.median(vals)))
                else:
                    self.assertNotIn(a.id, scores)
            lab.close()


if __name__ == '__main__':
    unittest.main()
