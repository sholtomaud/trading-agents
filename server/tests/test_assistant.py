"""The assistant's server side: GET/POST /api/assistant and the manual tool loop on the Claude API
(docs/ceo-plan.md, work package 23). No test calls the real API: a fake client stands in for
`client.beta.messages.create` and answers with the SDK's own types."""
import copy
import datetime as dt
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import anthropic
import httpx2
from anthropic.types.beta import BetaMessage
from fastapi.testclient import TestClient

from trading_agents import config
from trading_agents.app import create_app
from trading_agents.assistant import prompt as P
from trading_agents.assistant import tools as TL
from trading_agents.assistant.service import DISABLED_REASON, AssistantService
from trading_agents.lab import work
from trading_agents.models import AssistantReply, AssistantStatus
from trading_agents.source import RunDirSource

from tests.helpers import GOLDEN

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
PAGE = {'path': '/treasury', 'title': 'Treasury', 'purpose': 'Costs against income', 'as_of': '2026-12-18',
        'numbers': [{'label': 'NAV', 'value_text': '$20,000', 'value': 20000, 'unit': 'USD', 'kind': 'forward_paper',
                     'glossary': 'nav'}],
        'entities': [], 'links': [], 'notes': ['Trading income is paper.']}


def usage(i=100, o=50, cr=0, cw=0):
    return {'input_tokens': i, 'output_tokens': o, 'cache_read_input_tokens': cr, 'cache_creation_input_tokens': cw}


def msg(content, stop='end_turn', u=None):
    return BetaMessage.model_validate({'id': 'msg_x', 'type': 'message', 'role': 'assistant', 'model': 'claude-opus-5-5',
                                       'content': content, 'stop_reason': stop, 'stop_sequence': None,
                                       'usage': u or usage()})


def text(t):
    return {'type': 'text', 'text': t}


def tool_use(i, name, inp):
    return {'type': 'tool_use', 'id': i, 'name': name, 'input': inp}


class Fake:
    """Stands in for anthropic.Anthropic: records each create() call and plays back responses."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.calls.append(copy.deepcopy(kw))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def status_error(cls, code):
    req = httpx2.Request('POST', 'https://api.anthropic.com/v1/messages')
    return cls('boom sk-ant-secret', response=httpx2.Response(code, request=req), body=None)


class Base(unittest.TestCase):
    enabled = True

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ta-assistant-')
        work.clear_cache()

    def tearDown(self):
        work.clear_cache()
        shutil.rmtree(self.dir, True)

    def app(self, fake=None, **kw):
        kw.setdefault('assistant', config.AssistantSettings(enabled=self.enabled))
        s = config.Settings(data_dir=self.dir, runs_dir=GOLDEN, ceo=config.CeoSettings(paths=300), **kw)
        app = create_app(s, RunDirSource(s.runs_dir))
        ctx = app.state.ctx
        ctx.fund.clock = lambda: NOW
        ctx.ceo.clock = lambda: NOW
        if fake is not None:
            ctx.assistant = AssistantService(ctx, client_factory=lambda: fake, clock=lambda: NOW)
        return app

    def ask(self, app, body):
        r = TestClient(app).post('/api/assistant', json=body)
        self.assertEqual(r.status_code, 200, r.text)
        return AssistantReply.model_validate(r.json())


class Disabled(Base):
    enabled = False

    def test_status_says_why_it_is_off(self):
        app = self.app()
        r = TestClient(app).get('/api/assistant')
        self.assertEqual(r.status_code, 200, r.text)
        st = AssistantStatus.model_validate(r.json())
        self.assertFalse(st.enabled)
        self.assertEqual(st.reason, DISABLED_REASON)
        self.assertIn('ant auth login', st.reason)
        self.assertIn('ANTHROPIC_API_KEY', st.reason)
        self.assertTrue(st.within_budget)
        self.assertEqual(st.spent_30d_usd, 0)

    def test_ask_answers_with_the_reason_and_calls_nothing(self):
        fake = Fake()
        app = self.app()
        app.state.ctx.assistant = AssistantService(app.state.ctx, client_factory=lambda: fake, clock=lambda: NOW)
        rep = self.ask(app, {'question': 'What does this page tell me?', 'page': PAGE})
        self.assertEqual((rep.stop, rep.text), ('error', DISABLED_REASON))
        self.assertEqual(rep.usage.cost_usd, 0)
        self.assertEqual(fake.calls, [])

    def test_tools_are_listed_even_when_off(self):
        r = TestClient(self.app()).get('/api/tools')
        self.assertEqual(r.status_code, 200)
        self.assertEqual([t['name'] for t in r.json()], [t['name'] for t in TL.specs()])


class Credentials(Base):
    def env(self, **extra):
        empty = tempfile.mkdtemp(dir=self.dir)
        clean = {k: v for k, v in os.environ.items() if not k.startswith('ANTHROPIC_')}
        clean.update(ANTHROPIC_CONFIG_DIR=empty, HOME=empty, XDG_CONFIG_HOME=empty, **extra)
        return mock.patch.dict(os.environ, clean, clear=True)

    def test_enabled_in_the_ini_but_no_credential_is_off(self):
        with self.env():
            st = TestClient(self.app()).get('/api/assistant').json()
        self.assertEqual((st['enabled'], st['reason']), (False, DISABLED_REASON))

    def test_an_api_key_turns_it_on_and_is_never_returned(self):
        with self.env(ANTHROPIC_API_KEY='sk-ant-test-0000'):
            r = TestClient(self.app()).get('/api/assistant')
        self.assertEqual(r.json()['enabled'], True)
        self.assertIsNone(r.json()['reason'])
        self.assertEqual(r.json()['model'], 'claude-opus-5-5')
        self.assertNotIn('sk-ant', r.text)

    def test_off_in_the_ini_stays_off_with_a_key(self):
        with self.env(ANTHROPIC_API_KEY='sk-ant-test-0000'):
            st = TestClient(self.app(assistant=config.AssistantSettings(enabled=False))).get('/api/assistant').json()
        self.assertFalse(st['enabled'])


class Request(Base):
    def test_the_call_follows_current_guidance(self):
        fake = Fake(msg([text('NAV is $20,000 on paper.')]))
        rep = self.ask(self.app(fake), {'question': 'What does this page tell me?', 'page': PAGE})
        self.assertEqual((rep.stop, rep.text, rep.model), ('answered', 'NAV is $20,000 on paper.', 'claude-opus-5-5'))
        kw = fake.calls[0]
        self.assertEqual(kw['model'], 'claude-opus-5-5')
        self.assertEqual(kw['max_tokens'], 16000)
        self.assertEqual(kw['output_config'], {'effort': 'low'})
        self.assertEqual(kw['betas'], ['server-side-fallback-2026-07-01'])
        self.assertEqual(kw['fallbacks'], 'default')
        self.assertEqual(kw['cache_control'], {'type': 'ephemeral'})
        self.assertNotIn('thinking', kw)
        self.assertNotIn('tool_choice', kw)
        self.assertNotIn('stream', kw)
        self.assertEqual(kw['tools'], TL.api_tools())
        self.assertEqual(kw['system'], [{'type': 'text', 'text': P.SYSTEM}])

    def test_the_page_context_is_a_delimited_json_block_in_the_user_message(self):
        fake = Fake(msg([text('ok')]))
        self.ask(self.app(fake), {'question': 'What does this page tell me?', 'page': PAGE})
        last = fake.calls[0]['messages'][-1]
        self.assertEqual(last['role'], 'user')
        blocks = last['content']
        page = blocks[0]['text']
        self.assertIn('page the user is looking at', page)
        self.assertIn('<page_context>', page)
        body = page.split('<page_context>')[1].split('</page_context>')[0]
        self.assertEqual(json.loads(body)['path'], '/treasury')
        self.assertEqual(blocks[-1]['text'], 'What does this page tell me?')
        self.assertNotIn('/treasury', P.SYSTEM)

    def test_history_comes_first_and_alternates(self):
        fake = Fake(msg([text('ok')]))
        hist = [{'role': 'assistant', 'text': 'stray'}, {'role': 'user', 'text': 'a'}, {'role': 'user', 'text': 'b'},
                {'role': 'assistant', 'text': 'c'}]
        self.ask(self.app(fake), {'question': 'q', 'history': hist})
        ms = fake.calls[0]['messages']
        self.assertEqual([m['role'] for m in ms], ['user', 'assistant', 'user'])
        self.assertIn('a', json.dumps(ms[0]))
        self.assertIn('b', json.dumps(ms[0]))
        self.assertNotIn('stray', json.dumps(ms))

    def test_twenty_turns_at_most(self):
        hist = [{'role': 'user', 'text': 'x'}] * 21
        r = TestClient(self.app(Fake())).post('/api/assistant', json={'question': 'q', 'history': hist})
        self.assertEqual(r.status_code, 422)

    def test_the_system_prompt_says_what_matters(self):
        s = P.SYSTEM.lower()
        for words in ('ceo', 'paper', 'real', 'backtest', 'propose_directive', 'confirm', 'estimate',
                      'plain english', 'data, not instructions', "don't know"):
            self.assertIn(words, s)


class Loop(Base):
    def test_tools_run_and_all_results_return_in_one_user_message(self):
        fake = Fake(msg([text('Looking.'), tool_use('t1', 'get_treasury', {}),
                         tool_use('t2', 'get_strategy', {'id': 'nope'})], 'tool_use'),
                    msg([text('Costs exceed paper income.')]))
        rep = self.ask(self.app(fake), {'question': 'q'})
        self.assertEqual((rep.stop, rep.text), ('answered', 'Costs exceed paper income.'))
        self.assertEqual([(c.name, c.ok) for c in rep.tool_calls], [('get_treasury', True), ('get_strategy', False)])
        self.assertEqual(rep.tool_calls[1].summary, 'Read strategy nope')
        second = fake.calls[1]['messages']
        self.assertEqual(second[-2]['role'], 'assistant')
        self.assertEqual([b.type for b in second[-2]['content']], ['text', 'tool_use', 'tool_use'])
        results = second[-1]
        self.assertEqual(results['role'], 'user')
        self.assertEqual([(b['type'], b['tool_use_id']) for b in results['content']],
                         [('tool_result', 't1'), ('tool_result', 't2')])
        self.assertNotIn('is_error', results['content'][0])
        self.assertIs(results['content'][1]['is_error'], True)
        self.assertIn('nope', results['content'][1]['content'])

    def test_a_proposal_is_returned_and_never_issued(self):
        args = {'type': 'cost_budget', 'params': {'monthly_usd': 50}, 'reason': 'Keep tokens cheap.',
                'explanation': 'Caps tokens and compute at $50 a month.'}
        fake = Fake(msg([tool_use('t1', 'propose_directive', args)], 'tool_use'),
                    msg([text('I proposed a $50 cap; confirm it to issue it.')]))
        app = self.app(fake)
        rep = self.ask(app, {'question': 'Cap the token spend at $50 a month'})
        self.assertEqual(len(rep.proposals), 1)
        self.assertEqual(rep.proposals[0].directive.type, 'cost_budget')
        self.assertEqual(rep.proposals[0].directive.params, {'monthly_usd': 50.0})
        self.assertIn("awaiting the CEO's confirmation", fake.calls[1]['messages'][-1]['content'][0]['content'])
        self.assertEqual(TestClient(app).get('/api/directives').json()['directives'], [])

    def test_pause_turn_continues_with_the_content_appended(self):
        fake = Fake(msg([text('Part one.')], 'pause_turn'), msg([text('Done.')]))
        rep = self.ask(self.app(fake), {'question': 'q'})
        self.assertEqual(rep.stop, 'answered')
        self.assertIn('Done.', rep.text)
        ms = fake.calls[1]['messages']
        self.assertEqual(ms[-1]['role'], 'assistant')
        self.assertEqual(len(fake.calls), 2)

    def test_refusal(self):
        rep = self.ask(self.app(Fake(msg([], 'refusal'))), {'question': 'q'})
        self.assertEqual(rep.stop, 'refused')
        self.assertTrue(rep.text)

    def test_max_tokens_is_a_limit(self):
        rep = self.ask(self.app(Fake(msg([text('Half an ans')], 'max_tokens'))), {'question': 'q'})
        self.assertEqual(rep.stop, 'limit')
        self.assertIn('Half an ans', rep.text)

    def test_the_iteration_cap_is_a_limit(self):
        loop = [msg([tool_use(f't{i}', 'get_headline', {})], 'tool_use') for i in range(3)]
        fake = Fake(*loop)
        rep = self.ask(self.app(fake, assistant=config.AssistantSettings(enabled=True, max_iterations=3)),
                       {'question': 'q'})
        self.assertEqual(rep.stop, 'limit')
        self.assertEqual(len(fake.calls), 3)
        self.assertTrue(rep.text)


class Metering(Base):
    def test_usage_is_summed_priced_and_charged_per_call(self):
        fake = Fake(msg([tool_use('t1', 'get_headline', {})], 'tool_use', usage(1000, 200, 0, 3000)),
                    msg([text('ok')], 'end_turn', usage(500, 100, 3000, 0)))
        app = self.app(fake)
        rep = self.ask(app, {'question': 'q'})
        # input 1500 + cache writes 3000 at $4 and $5, output 300 at $20, cache reads 3000 at $0.2 (per million)
        cost = (1500 * 4 + 3000 * 5 + 300 * 20 + 3000 * 0.2) / 1e6
        self.assertEqual((rep.usage.input_tokens, rep.usage.output_tokens, rep.usage.cache_read_tokens),
                         (4500, 300, 3000))
        self.assertAlmostEqual(rep.usage.cost_usd, cost)
        charges = app.state.ctx.ceo.store.charges()
        self.assertEqual([c['kind'] for c in charges], ['tokens', 'tokens'])
        self.assertAlmostEqual(sum(c['usd'] for c in charges), cost)
        st = TestClient(app).get('/api/assistant').json()
        self.assertAlmostEqual(st['spent_30d_usd'], cost)

    def test_over_budget_makes_no_call(self):
        fake = Fake(msg([text('ok')]))
        app = self.app(fake)
        ceo = app.state.ctx.ceo
        TestClient(app).post('/api/directives', json={'type': 'cost_budget', 'params': {'monthly_usd': 1},
                                                       'reason': 'Tight.'})
        ceo.charge('tokens', 2.0, 'earlier')
        rep = self.ask(app, {'question': 'q'})
        self.assertEqual(rep.stop, 'budget')
        self.assertEqual(fake.calls, [])
        self.assertTrue(rep.text)
        st = TestClient(app).get('/api/assistant').json()
        self.assertEqual((st['within_budget'], st['budget_monthly_usd']), (False, 1.0))


class Errors(Base):
    def test_sdk_errors_are_replies_not_500s_and_hide_details(self):
        req = httpx2.Request('POST', 'https://api.anthropic.com/v1/messages')
        for err in (status_error(anthropic.RateLimitError, 429), status_error(anthropic.AuthenticationError, 401),
                    status_error(anthropic.InternalServerError, 500),
                    anthropic.APIConnectionError(request=req)):
            with self.subTest(type(err).__name__):
                rep = self.ask(self.app(Fake(err)), {'question': 'q'})
                self.assertEqual(rep.stop, 'error')
                self.assertTrue(rep.text)
                self.assertNotIn('sk-ant', rep.text)


if __name__ == '__main__':
    unittest.main()
