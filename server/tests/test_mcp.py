"""The MCP server over stdio: python -m trading_agents.mcp --config <ini> (docs/ceo-plan.md, work package 22).
JSON-RPC 2.0, one message per line, serving the same tool list as the assistant."""
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from fastapi.testclient import TestClient

from trading_agents import config, mcp
from trading_agents.app import create_app
from trading_agents.assistant import tools as TL
from trading_agents.lab import work
from trading_agents.source import RunDirSource

from tests.helpers import GOLDEN

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Handle(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='ta-mcp-')
        work.clear_cache()
        s = config.Settings(data_dir=self.dir, runs_dir=GOLDEN, ceo=config.CeoSettings(paths=300))
        self.app = create_app(s, RunDirSource(s.runs_dir))
        self.ctx = self.app.state.ctx
        self.ctx.fund.clock = lambda: NOW
        self.ctx.ceo.clock = lambda: NOW
        self.server = mcp.Server(self.ctx, clock=lambda: NOW)

    def tearDown(self):
        work.clear_cache()
        shutil.rmtree(self.dir, True)

    def rpc(self, method, params=None, id_=1):
        msg = {'jsonrpc': '2.0', 'id': id_, 'method': method}
        if params is not None:
            msg['params'] = params
        r = self.server.handle(msg)
        self.assertEqual((r['jsonrpc'], r['id']), ('2.0', id_))
        return r

    def test_initialize_echoes_the_protocol_and_offers_tools(self):
        r = self.rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                                    'clientInfo': {'name': 't', 'version': '0'}})['result']
        self.assertEqual(r['protocolVersion'], '2025-06-18')
        self.assertIn('tools', r['capabilities'])
        self.assertEqual(r['serverInfo']['name'], 'trading-agents')
        self.assertEqual(self.rpc('initialize', {})['result']['protocolVersion'], mcp.PROTOCOL_VERSION)

    def test_notifications_get_no_answer(self):
        self.assertIsNone(self.server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'}))

    def test_tools_list_is_the_assistant_list(self):
        tools = self.rpc('tools/list')['result']['tools']
        self.assertEqual([t['name'] for t in tools], [t['name'] for t in TL.specs()])
        for t, spec in zip(tools, TL.specs()):
            self.assertEqual(t['inputSchema'], spec['input_schema'])
            self.assertEqual(t['description'], spec['description'])
            self.assertEqual(t['annotations']['readOnlyHint'], not spec['writes'])

    def test_tools_call_reads_the_app(self):
        r = self.rpc('tools/call', {'name': 'get_treasury', 'arguments': {}})['result']
        self.assertIs(r['isError'], False)
        self.assertEqual(json.loads(r['content'][0]['text']), TestClient(self.app).get('/api/treasury').json())

    def test_tools_call_failures_are_tool_errors(self):
        for params in ({'name': 'get_strategy', 'arguments': {'id': 'nope'}}, {'name': 'nope', 'arguments': {}},
                       {'name': 'get_fund', 'arguments': {'x': 1}}):
            with self.subTest(params):
                r = self.rpc('tools/call', params)['result']
                self.assertIs(r['isError'], True)
                self.assertTrue(r['content'][0]['text'])

    def test_propose_directive_only_proposes(self):
        r = self.rpc('tools/call', {'name': 'propose_directive', 'arguments': {
            'type': 'solvency', 'params': {'reserve_months': 6}, 'reason': 'Six months.', 'explanation': 'x'}})['result']
        self.assertIs(r['isError'], False)
        text = r['content'][0]['text']
        self.assertIn('confirm', text)
        self.assertIn('in the app', text)
        self.assertEqual(json.loads(text)['proposal']['directive']['params'], {'reserve_months': 6.0})
        self.assertEqual(TestClient(self.app).get('/api/directives').json()['directives'], [])

    def test_unknown_methods_and_ping(self):
        self.assertEqual(self.rpc('ping')['result'], {})
        self.assertEqual(self.rpc('resources/list')['error']['code'], -32601)

    def test_serve_reads_lines_and_writes_one_json_per_line(self):
        lines = [json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {}}), '',
                 json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}), 'not json',
                 json.dumps({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})]
        out = io.StringIO()
        self.server.serve(io.StringIO('\n'.join(lines) + '\n'), out)
        got = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual([g.get('id') for g in got], [1, None, 2])
        self.assertEqual(got[1]['error']['code'], -32700)


class Process(unittest.TestCase):
    def test_the_command_serves_over_stdio(self):
        d = tempfile.mkdtemp(prefix='ta-mcp-')
        self.addCleanup(shutil.rmtree, d, True)
        ini = os.path.join(d, 'c.ini')
        with open(ini, 'w') as f:
            f.write(f'[data]\ndir = {d}\nruns_dir = {GOLDEN}\n')
        msgs = [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}},
                {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'}]
        p = subprocess.run([sys.executable, '-m', 'trading_agents.mcp', '--config', ini], cwd=SERVER,
                           input=''.join(json.dumps(m) + '\n' for m in msgs), capture_output=True, text=True,
                           timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        got = [json.loads(x) for x in p.stdout.splitlines()]
        self.assertEqual([g['id'] for g in got], [1, 2])
        self.assertEqual(len(got[1]['result']['tools']), len(TL.specs()))


if __name__ == '__main__':
    unittest.main()
