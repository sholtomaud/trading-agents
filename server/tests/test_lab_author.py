"""The strategy author: Claude proposes a new method family from the ledger; the lab vets it.

The author reads only train and validation results (never a test-window metric), asks Claude once
for a family as code with structured output, vets it (an import and name allow-list, then mechanics
in a separate process: determinism, bounds, costs, causality on synthetic prices), and writes it to
`lab/methods/authored/` with a test file. A person reviews the change as a pull request; nothing
is registered until it is merged. These tests use a fake client: no network.
"""
import datetime as dt
import json
import os
import shutil
import tempfile
import textwrap
import types
import unittest

from tests.test_lab_rooms import Clock, fixture_settings
from trading_agents import config
from trading_agents.lab import author as AU
from trading_agents.lab.rooms import Lab

GOOD = textwrap.dedent('''
    """Momentum on one perpetual: long when the close is above its n-bar mean, short below."""
    from __future__ import annotations

    import numpy as np

    from trading_agents.lab.methods import simulator as S
    from trading_agents.lab.methods.base import Choice, Float, Int
    from trading_agents.lab.methods.perp import PerpMethod


    class Momentum(PerpMethod):
        family = 'momentum_test'
        space = dict(interval=Choice(('1h', '4h')), n=Int(10, 100), band=Float(0.0, 0.05),
                     vol_lookback=Int(24, 120), vol_target=Float(0.1, 1.0), max_lev=Float(0.25, 2.0))

        def warmup(self, params):
            return max(params['n'], params['vol_lookback'] + 1)

        def decider(self, params, bars, bar_ms):
            c = bars[:, 4]
            m = S.rolling_mean(c, params['n'])
            vol = S.realised_vol(c, params['vol_lookback'], bar_ms)
            band, target, lev = params['band'], params['vol_target'], params['max_lev']

            def decide(i, side, held):
                if not np.isfinite(m[i]):
                    return None
                want = 1 if c[i] > m[i] * (1 + band) else -1 if c[i] < m[i] * (1 - band) else 0
                if want == side:
                    return None
                return (want, S.vol_size(vol[i], target, lev)) if want else (0, 0.0)
            return decide
''')

PEEKS = GOOD.replace("        m = S.rolling_mean(c, params['n'])",
                     "        m = np.r_[c[1:], c[-1]]  # tomorrow's close: looks ahead")

EVIL = GOOD.replace('import numpy as np', 'import numpy as np\nimport os')
SNEAKY = GOOD.replace("        c = bars[:, 4]", "        c = bars[:, 4]\n        open('/tmp/x', 'w')")


def proposal(source=GOOD, family='momentum_test', class_name='Momentum'):
    return {'family': family, 'class_name': class_name, 'summary': 'Momentum against a moving mean.',
            'rationale': 'Trend families generalised better than mean reversion in the brief.', 'source': source}


class FakeClient:
    """Answers messages.create like the SDK: one text block holding the structured JSON."""

    def __init__(self, payload, stop='end_turn'):
        self.payload, self.stop, self.calls = payload, stop, []
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.calls.append(kw)
        block = types.SimpleNamespace(type='text', text=json.dumps(self.payload))
        usage = types.SimpleNamespace(input_tokens=1000, output_tokens=2000, cache_read_input_tokens=0,
                                      cache_creation_input_tokens=0)
        return types.SimpleNamespace(content=[block], stop_reason=self.stop, usage=usage, model='claude-opus-5-5')


class Brief(unittest.TestCase):
    def test_reads_train_and_validation_never_test(self):
        with tempfile.TemporaryDirectory() as d:
            lab = Lab(fixture_settings(d, room_families=(('velez_gate', 'trend'),), agents_per_room=2,
                                       min_validation_sharpe=-100.0, min_validation_trades=0), clock=Clock())
            lab.setup()
            lab.run_inline(3)
            self.assertGreater(lab.ledger.count_tests(room_id='room-1') +
                               sum(a.state == 'evaluating' for a in lab.store.agents()), 0)
            b = AU.brief(lab)
            fams = {f['family'] for f in b['families']}
            self.assertEqual(fams, {'velez_gate', 'trend'})
            for f in b['families']:
                for key in ('agents', 'evaluations', 'median_best_train_sharpe', 'median_best_validation_sharpe'):
                    self.assertIn(key, f)
            text = json.dumps(b)
            self.assertNotIn('test', text.replace('tested', '').lower().replace('latest', ''))
            self.assertEqual(b['windows'], {'train': ['2026-04-01', '2026-08-01'], 'validation': ['2026-08-01', '2026-10-01']})
            lab.close()


class Vet(unittest.TestCase):
    def test_a_sound_family_passes(self):
        self.assertEqual(AU.vet(proposal()), [])

    def test_forbidden_imports_and_names_are_refused(self):
        self.assertTrue(any('import os' in p for p in AU.vet(proposal(EVIL))))
        self.assertTrue(any("'open'" in p for p in AU.vet(proposal(SNEAKY))))

    def test_looking_ahead_is_caught(self):
        problems = AU.vet(proposal(PEEKS))
        self.assertTrue(any('future' in p for p in problems), problems)

    def test_family_name_must_be_new_and_match(self):
        self.assertTrue(AU.vet(proposal(family='trend')))
        self.assertTrue(AU.vet(proposal(family='Bad Name')))
        self.assertTrue(AU.vet(proposal(class_name='Nope')))

    def test_relative_imports_are_refused(self):
        rel = GOOD.replace('from trading_agents.lab.methods import simulator as S', 'from . import simulator as S')
        self.assertTrue(any('absolute' in p for p in AU.vet(proposal(rel))))

    def test_code_that_does_not_import_is_reported(self):
        self.assertTrue(AU.vet(proposal('def (:')))


class Propose(unittest.TestCase):
    def settings(self, **kw):
        a = dict(enabled=True)
        a.update(kw)
        return config.AssistantSettings(**a)

    def test_one_structured_call_and_its_cost(self):
        c = FakeClient(proposal())
        out = AU.propose(c, self.settings(), {'families': []})
        self.assertEqual(out['proposal']['family'], 'momentum_test')
        (kw,) = c.calls
        self.assertEqual(kw['model'], 'claude-opus-5-5')
        self.assertEqual(kw['output_config']['format']['type'], 'json_schema')
        self.assertNotIn('tool_choice', kw)
        self.assertAlmostEqual(out['cost_usd'], (1000 * 4.0 + 2000 * 20.0) / 1e6)

    def test_refusal_and_cut_off_are_errors(self):
        for stop in ('refusal', 'max_tokens'):
            with self.assertRaises(AU.AuthorError):
                AU.propose(FakeClient(proposal(), stop=stop), self.settings(), {'families': []})


class Write(unittest.TestCase):
    def test_writes_the_module_and_a_test_under_the_repo(self):
        with tempfile.TemporaryDirectory() as root:
            paths = AU.write(proposal(), root)
            mod = os.path.join(root, 'server', 'trading_agents', 'lab', 'methods', 'authored', 'momentum_test.py')
            test = os.path.join(root, 'server', 'tests', 'test_authored_momentum_test.py')
            self.assertEqual(sorted(paths), sorted([mod, test]))
            with open(mod) as f:
                self.assertIn('class Momentum(PerpMethod)', f.read())
            with open(test) as f:
                self.assertIn("AU.vet", f.read())
            with self.assertRaises(FileExistsError):
                AU.write(proposal(), root)


class Command(unittest.TestCase):
    def test_end_to_end_with_a_fake_client_charges_the_ceo_meter(self):
        from trading_agents.assistant import service as SV
        from trading_agents.ceo.store import CeoStore
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as repo:
            ini = os.path.join(d, 'c.ini')
            with open(ini, 'w') as f:
                f.write(f'[data]\ndir = {d}\nmarket = fixtures\n[lab]\nenabled = true\nrooms = 1\nagents_per_room = 2\n'
                        'seed = 3\nroom_families = velez_gate\nsymbols = BTCUSDT\nsymbols_per_room = 1\n'
                        'train_start = 2026-04-01\nvalidation_start = 2026-08-01\ntest_start = 2026-10-01\n'
                        'test_end = 2026-12-01\nhistory_days = 31\nchildren = 3\ngeneration_seconds = 0\n'
                        '[assistant]\nenabled = true\n')
            s = config.load(ini)
            lab = Lab(s, clock=Clock())
            lab.setup()
            lab.run_inline(2)
            lab.close()
            fake = FakeClient(proposal())
            orig = SV.default_client
            SV.default_client = lambda: fake
            try:
                self.assertEqual(AU.main(['--config', ini, '--repo', repo]), 0)
            finally:
                SV.default_client = orig
            self.assertTrue(os.path.exists(os.path.join(repo, 'server', 'trading_agents', 'lab', 'methods', 'authored',
                                                        'momentum_test.py')))
            st = CeoStore(s.ceo_db)
            (c,) = st.charges()
            st.close()
            self.assertEqual(c['kind'], 'tokens')
            self.assertAlmostEqual(c['usd'], (1000 * 4.0 + 2000 * 20.0) / 1e6)
            self.assertIn('strategy author', c['what'])

    def test_a_vetting_failure_writes_nothing(self):
        from trading_agents.assistant import service as SV
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as repo:
            ini = os.path.join(d, 'c.ini')
            with open(ini, 'w') as f:
                f.write(f'[data]\ndir = {d}\nmarket = fixtures\n[lab]\nenabled = true\nrooms = 1\nagents_per_room = 1\n'
                        'room_families = velez_gate\nsymbols = BTCUSDT\nsymbols_per_room = 1\ntrain_start = 2026-04-01\n'
                        'validation_start = 2026-08-01\ntest_start = 2026-10-01\ntest_end = 2026-12-01\n'
                        'history_days = 31\ngeneration_seconds = 0\n[assistant]\nenabled = true\n')
            lab = Lab(config.load(ini), clock=Clock())
            lab.setup()
            lab.run_inline(1)
            lab.close()
            orig = SV.default_client
            SV.default_client = lambda: FakeClient(proposal(PEEKS))
            try:
                self.assertEqual(AU.main(['--config', ini, '--repo', repo]), 1)
            finally:
                SV.default_client = orig
            self.assertEqual(os.listdir(repo), [])


class Discovery(unittest.TestCase):
    def test_authored_modules_register_and_are_known_to_config(self):
        from trading_agents.lab import methods
        from trading_agents.lab.methods import authored
        here = os.path.dirname(authored.__file__)
        path = os.path.join(here, 'momentum_test.py')
        self.assertFalse(os.path.exists(path))
        try:
            with open(path, 'w') as f:
                f.write(GOOD)
            self.assertIn('momentum_test', config.known_families())
            reg = methods.discover()
            self.assertIn('momentum_test', reg)
            self.assertIn('trend', reg)
        finally:
            os.remove(path)
            shutil.rmtree(os.path.join(here, '__pycache__'), ignore_errors=True)
        self.assertNotIn('momentum_test', config.known_families())


if __name__ == '__main__':
    unittest.main()
