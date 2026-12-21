"""The app's tools over the Model Context Protocol (stdio): python -m trading_agents.mcp --config <ini>.

JSON-RPC 2.0 with the standard library, one JSON message per line on stdin and stdout (docs/ceo-plan.md,
work package 22). It serves the same tool list as the in-app assistant (assistant/tools.py), run in process
against the same data the server reads. propose_directive only proposes: the CEO confirms it in the app.
Logs go to stderr; stdout carries only protocol messages.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
from typing import IO, Any, Callable

from . import __version__
from .assistant import tools as TL

PROTOCOL_VERSION = '2025-06-18'
CONFIRM = ('This is a proposal only; nothing was issued. The CEO must confirm it in the app (Directives page, '
           'or POST /api/directives with `directive`).')


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class Server:
    def __init__(self, ctx: Any, clock: Callable[[], dt.datetime] | None = None):
        self.ctx = ctx
        self.clock = clock or _utcnow

    def _tools(self) -> list[dict]:
        return [{'name': t['name'], 'description': t['description'], 'inputSchema': t['input_schema'],
                 'annotations': {'readOnlyHint': not t['writes']}} for t in TL.specs()]

    def _call(self, params: dict) -> dict:
        name = params.get('name')
        r = TL.call(self.ctx, name if isinstance(name, str) else '', params.get('arguments') or {}, self.clock())
        text = r.text
        if r.ok and r.proposal is not None:
            text = json.dumps({'status': CONFIRM, 'proposal': r.proposal}, ensure_ascii=False)
        return {'content': [{'type': 'text', 'text': text}], 'isError': not r.ok}

    def handle(self, msg: Any) -> dict | None:
        """One JSON-RPC message in, its response out; None for notifications."""
        if not isinstance(msg, dict) or 'method' not in msg:
            return {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32600, 'message': 'Invalid request'}}
        if 'id' not in msg:
            return None
        id_, method = msg['id'], msg['method']
        params = msg.get('params') if isinstance(msg.get('params'), dict) else {}

        def ok(result: dict) -> dict:
            return {'jsonrpc': '2.0', 'id': id_, 'result': result}

        if method == 'initialize':
            return ok({'protocolVersion': params.get('protocolVersion') or PROTOCOL_VERSION,
                       'capabilities': {'tools': {}},
                       'serverInfo': {'name': 'trading-agents', 'version': __version__},
                       'instructions': 'Read tools over the fund, its floors, strategies, lab and treasury. '
                                       'Trading income is paper; costs are real; backtests never rank. '
                                       'propose_directive only proposes: the CEO confirms it in the app.'})
        if method == 'ping':
            return ok({})
        if method == 'tools/list':
            return ok({'tools': self._tools()})
        if method == 'tools/call':
            return ok(self._call(params))
        return {'jsonrpc': '2.0', 'id': id_, 'error': {'code': -32601, 'message': f'Method not found: {method}'}}

    def serve(self, stdin: IO[str], stdout: IO[str]) -> None:
        for line in stdin:
            if not line.strip():
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                r: dict | None = {'jsonrpc': '2.0', 'id': None, 'error': {'code': -32700, 'message': 'Parse error'}}
            else:
                r = self.handle(msg)
            if r is not None:
                stdout.write(json.dumps(r, ensure_ascii=False) + '\n')
                stdout.flush()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--config', help='.ini file (default: $TRADING_AGENTS_CONFIG or server/config.ini)')
    a = ap.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    from . import config
    from .__main__ import build
    app = build(config.load(a.config))   # background tasks start only under uvicorn, so none run here
    Server(app.state.ctx).serve(sys.stdin, sys.stdout)


if __name__ == '__main__':
    main()
