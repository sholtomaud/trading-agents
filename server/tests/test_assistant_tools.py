"""The tool registry: the app functions an LLM may call, shared by the assistant, GET /api/tools and the MCP
server (docs/ceo-plan.md, work packages 22 and 23). Each tool runs the same service code its REST endpoint
does, in process."""
import datetime as dt
import json
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from trading_agents import config
from trading_agents.app import create_app
from trading_agents.assistant import tools as TL
from trading_agents.lab import work
from trading_agents.models import ToolSpec
from trading_agents.source import RunDirSource

from tests.helpers import GOLDEN

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 19, 10, 0, tzinfo=UTC)

READ_TOOLS = ('get_alerts', 'get_directives', 'get_events', 'get_floor', 'get_floor_live', 'get_fund',
              'get_glossary', 'get_headline', 'get_lab_agent', 'get_lab_agents', 'get_lab_rooms', 'get_pool',
              'get_runway', 'get_strategies', 'get_strategy', 'get_trader', 'get_treasury', 'get_trial',
              'get_trials')


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ta-tools-')
        work.clear_cache()
        s = config.Settings(data_dir=self.dir, runs_dir=GOLDEN, ceo=config.CeoSettings(paths=300))
        self.app = create_app(s, RunDirSource(s.runs_dir))
        self.ctx = self.app.state.ctx
        self.ctx.fund.clock = lambda: NOW
        self.ctx.ceo.clock = lambda: NOW

    def tearDown(self):
        work.clear_cache()
        shutil.rmtree(self.dir, True)

    def call(self, name, args=None):
        return TL.call(self.ctx, name, args or {}, NOW)


class Registry(unittest.TestCase):
    def test_names_sorted_and_complete(self):
        names = [t['name'] for t in TL.specs()]
        self.assertEqual(names, sorted(names))
        self.assertEqual(set(names), set(READ_TOOLS) | {'propose_directive'})

    def test_schemas_are_closed_objects_and_only_proposals_write(self):
        for t in TL.specs():
            with self.subTest(t['name']):
                ToolSpec.model_validate(t)
                s = t['input_schema']
                self.assertEqual(s['type'], 'object')
                self.assertIs(s['additionalProperties'], False)
                self.assertIsInstance(s['required'], list)
                self.assertTrue(set(s['required']) <= set(s['properties']))
                self.assertEqual(t['writes'], t['name'] == 'propose_directive')
                self.assertGreater(len(t['description']), 20)

    def test_api_definitions_are_strict_and_deterministic(self):
        a, b = TL.api_tools(), TL.api_tools()
        self.assertEqual(json.dumps(a), json.dumps(b))
        self.assertEqual([t['name'] for t in a], [t['name'] for t in TL.specs()])
        for t in a:
            self.assertEqual(set(t), {'name', 'description', 'input_schema', 'strict'})
            self.assertIs(t['strict'], True)

    def test_shrink_downsamples_long_equity_series_and_says_so(self):
        series = [[(dt.date(2025, 1, 1) + dt.timedelta(days=i)).isoformat(), 100.0 + i] for i in range(500)]
        out, notes = TL.shrink({'equity': series, 'name': 'x'})
        self.assertLessEqual(len(out['equity']), TL.MAX_POINTS)
        self.assertEqual(out['equity'][0], series[0])
        self.assertEqual(out['equity'][-1], series[-1])
        self.assertTrue(any('500' in n for n in notes))

    def test_shrink_cuts_long_lists_and_leaves_short_ones(self):
        out, notes = TL.shrink({'rows': list(range(300)), 'few': [1, 2]})
        self.assertEqual(len(out['rows']), TL.MAX_ITEMS)
        self.assertEqual(out['few'], [1, 2])
        self.assertTrue(notes)
        self.assertEqual(TL.shrink({'a': 1}), ({'a': 1}, []))


class ReadTools(Base):
    def test_every_read_tool_answers_on_the_golden_fund(self):
        ids = {'get_floor': {'floor_id': 'directional'}, 'get_trial': {'id': 'trend_1d'}}
        for name in READ_TOOLS:
            if name in ('get_strategy', 'get_trader', 'get_lab_agent'):
                continue
            with self.subTest(name):
                r = self.call(name, ids.get(name))
                self.assertTrue(r.ok, r.text)
                json.loads(r.text)
                self.assertTrue(r.summary)
                self.assertIsNone(r.proposal)

    def test_results_match_the_rest_endpoints(self):
        c = TestClient(self.app)
        self.assertEqual(json.loads(self.call('get_treasury').text), c.get('/api/treasury').json())
        self.assertEqual(json.loads(self.call('get_glossary').text), c.get('/api/glossary').json())
        self.assertEqual(json.loads(self.call('get_trials').text), c.get('/api/trials').json())
        self.assertEqual(json.loads(self.call('get_directives').text), c.get('/api/directives').json())

    def test_strategy_and_trader_by_id(self):
        board = json.loads(self.call('get_strategies').text)
        sid = board['strategies'][0]['id']
        r = self.call('get_strategy', {'id': sid})
        self.assertTrue(r.ok, r.text)
        self.assertIn(sid, r.summary)
        fl = json.loads(self.call('get_floor', {'floor_id': 'directional'}).text)
        tid = fl['traders_list'][0]['id']
        self.assertTrue(self.call('get_trader', {'id': tid}).ok)

    def test_glossary_filters_by_term(self):
        all_ = json.loads(self.call('get_glossary').text)
        some = json.loads(self.call('get_glossary', {'term': 'runway'}).text)
        self.assertTrue(0 < len(some) < len(all_))

    def test_events_limit_is_clamped(self):
        r = self.call('get_events', {'limit': 100000})
        self.assertTrue(r.ok)
        self.assertLessEqual(len(json.loads(r.text)), 200)

    def test_unknown_ids_bad_arguments_and_unknown_tools_fail_in_words(self):
        for name, args in (('get_strategy', {'id': 'nope'}), ('get_trader', {'id': 'nope'}),
                           ('get_floor', {'floor_id': 'nope'}), ('get_trial', {'id': 'nope'}),
                           ('get_lab_agent', {'id': 'nope'}), ('get_strategy', {}),
                           ('get_strategies', {'floor': 'moon'}), ('get_events', {'limit': 'ten'}),
                           ('get_fund', {'surprise': 1}), ('no_such_tool', {})):
            with self.subTest(name, args=args):
                r = self.call(name, args)
                self.assertFalse(r.ok)
                self.assertTrue(r.text)
                self.assertNotIn('Traceback', r.text)

    def test_lab_off_answers_like_the_endpoints(self):
        self.assertEqual(json.loads(self.call('get_lab_rooms').text)['enabled'], False)
        self.assertEqual(json.loads(self.call('get_pool').text)['enabled'], False)
        self.assertEqual(json.loads(self.call('get_lab_agents').text)['total'], 0)

    def test_long_series_are_downsampled_with_a_note(self):
        r = self.call('get_trial', {'id': 'trend_1d'})
        doc = json.loads(r.text)
        if 'truncated' in doc:
            self.assertIn('data', doc)
        self.assertLess(len(r.text), TL.MAX_CHARS + 500)


class ProposeDirective(Base):
    def test_a_valid_directive_is_proposed_not_issued(self):
        r = self.call('propose_directive', {'type': 'solvency', 'scope_kind': 'fund',
                                            'params': {'reserve_months': 6}, 'reason': 'Keep six months of costs.',
                                            'explanation': 'Holds a reserve before risk.'})
        self.assertTrue(r.ok, r.text)
        self.assertIn("awaiting the CEO's confirmation", r.text)
        self.assertEqual(r.proposal['directive']['type'], 'solvency')
        self.assertEqual(r.proposal['directive']['params'], {'reserve_months': 6.0})
        self.assertEqual(r.proposal['explanation'], 'Holds a reserve before risk.')
        self.assertEqual(TestClient(self.app).get('/api/directives').json()['directives'], [])

    def test_symbols_are_normalised(self):
        r = self.call('propose_directive', {'type': 'symbol_ban', 'params': {'symbols': ['dogeusdt']},
                                            'reason': 'No meme coins.', 'explanation': 'x'})
        self.assertTrue(r.ok, r.text)
        self.assertEqual(r.proposal['directive']['params'], {'symbols': ['DOGEUSDT']})

    def test_an_invalid_directive_is_an_error_with_the_reason(self):
        for args, words in (({'type': 'solvency', 'params': {}, 'reason': 'r', 'explanation': 'x'}, 'reserve_months'),
                            ({'type': 'max_drawdown', 'params': {'limit': 2}, 'reason': 'r', 'explanation': 'x'},
                             'limit'),
                            ({'type': 'teleport', 'params': {}, 'reason': 'r', 'explanation': 'x'}, 'type'),
                            ({'type': 'note', 'params': {'text': 'hi'}, 'reason': ' ', 'explanation': 'x'},
                             'reason')):
            with self.subTest(args):
                r = self.call('propose_directive', args)
                self.assertFalse(r.ok)
                self.assertIsNone(r.proposal)
                self.assertIn(words, r.text)


class ToolsEndpoint(Base):
    def test_get_tools_returns_the_registry(self):
        got = TestClient(self.app).get('/api/tools')
        self.assertEqual(got.status_code, 200, got.text)
        self.assertEqual(got.json(), [ToolSpec.model_validate(t).model_dump(mode='json') for t in TL.specs()])


if __name__ == '__main__':
    unittest.main()
