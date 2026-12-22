"""The tool registry: app functions an LLM may call (docs/ceo-plan.md, "App functions as tools").

One list serves the in-app assistant (service.py), GET /api/tools and the MCP server (trading_agents.mcp).
Each read tool runs, in process, the same service call its REST endpoint makes and validates the result
through the same response model, so a tool can never say something the pages don't. Results are JSON;
long equity series are downsampled and long lists cut, with a note saying so.

propose_directive is the only tool that `writes`, and it doesn't: it checks a directive with the same
validator POST /api/directives uses and hands it back as a proposal. Only the CEO issues directives.
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from typing import Any, Callable, get_args

from pydantic import ValidationError

from .. import trials as T
from ..ceo import directives as D
from ..models import (Alert, DirectiveIn, DirectiveState, FloorDetail, FloorName, FloorRisk, FloorRiskCalls, Fund, GlossaryEntry, Headline,
                      LabAgentDetail, LabAgentPage, LabRooms, Leaderboard, PoolStats, RunwayHistory, Strategy,
                      StrategyStatus, Trader, Treasury)

MAX_POINTS = 60      # an equity series longer than this is downsampled to it
MAX_ITEMS = 50       # any other list longer than this is cut to it
GLOSSARY_ITEMS = 500  # the glossary is reference: the model gets all of it, within MAX_CHARS
MAX_CHARS = 60_000   # the serialised result is cut past this
EVENTS_MAX = 200
LAB_AGENTS_MAX = 100
LAB_SORTS = ('validation', 'train', 'trials', 'generation', 'activity', 'id')
PROPOSED = ("Proposed, awaiting the CEO's confirmation. Nothing has been issued: the CEO confirms it in the app "
            '(POST /api/directives).')


class ToolError(Exception):
    """A tool failed in a way the model should hear about, in words."""


@dataclass(frozen=True)
class Result:
    ok: bool
    text: str                      # what goes back to the model: JSON, or the error in words
    summary: str                   # what was looked up, in words, for the reply's tool_calls
    proposal: dict | None = None   # a DirectiveProposal, from propose_directive only


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    properties: dict
    required: tuple[str, ...]
    run: Callable[[Any, dict, dt.datetime], Any]
    summary: Callable[[dict], str]
    writes: bool = False
    max_items: int = MAX_ITEMS  # lists in the result longer than this are cut

    def schema(self) -> dict:
        return {'type': 'object', 'properties': self.properties, 'required': list(self.required),
                'additionalProperties': False}


def _str(desc: str, enum: tuple[str, ...] | None = None) -> dict:
    return {'type': 'string', 'description': desc, **({'enum': list(enum)} if enum else {})}


def _int(desc: str) -> dict:
    return {'type': 'integer', 'description': desc}


# -- downsampling and cutting

def _is_series(xs: list) -> bool:
    return bool(xs) and all(isinstance(p, (list, tuple)) and len(p) == 2 and isinstance(p[0], str)
                            and isinstance(p[1], (int, float)) and not isinstance(p[1], bool) for p in xs)


def _downsample(xs: list, n: int) -> list:
    if len(xs) <= n:
        return list(xs)
    step = (len(xs) - 1) / (n - 1)
    return [xs[round(i * step)] for i in range(n)]


def shrink(obj: Any, path: str = '', max_items: int = MAX_ITEMS) -> tuple[Any, list[str]]:
    """Downsample long [date, value] series and cut lists longer than max_items. Returns the result and notes on
    what changed."""
    notes: list[str] = []
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            out[k], n = shrink(v, f'{path}.{k}' if path else str(k), max_items)
            notes += n
        return out, notes
    if isinstance(obj, list):
        where = path or 'the result'
        if len(obj) > MAX_POINTS and _is_series(obj):
            notes.append(f'{where}: series downsampled from {len(obj)} to {MAX_POINTS} points (first and last kept)')
            return [list(p) for p in _downsample(obj, MAX_POINTS)], notes
        items = obj
        if len(obj) > max_items:
            notes.append(f'{where}: list cut to the first {max_items} of {len(obj)} items')
            items = obj[:max_items]
        out_list = []
        for i, v in enumerate(items):
            x, n = shrink(v, f'{where}[{i}]', max_items)
            out_list.append(x)
            notes += n
        return out_list, notes
    return obj, notes


def render(data: Any, max_items: int = MAX_ITEMS) -> str:
    """JSON for the model: the data, or {"data", "truncated"} when anything was cut, within MAX_CHARS."""
    data, notes = shrink(data, max_items=max_items)
    doc = {'data': data, 'truncated': notes} if notes else data
    text = json.dumps(doc, separators=(',', ':'), ensure_ascii=False)
    if len(text) > MAX_CHARS:
        text = json.dumps({'truncated': notes + [f'result cut at {MAX_CHARS} of {len(text)} characters'],
                           'partial_json': text[:MAX_CHARS]}, ensure_ascii=False)
    return text


# -- the services, as the endpoints call them

def _dump(model, data) -> Any:
    return model.model_validate(data).model_dump(mode='json')


def _ceo(ctx):
    if ctx.ceo is None:
        raise ToolError('the treasury is not running')
    return ctx.ceo


def _fund(ctx):
    if ctx.fund is None:
        raise ToolError('the strategy pool is not running')
    return ctx.fund


def _found(x, what: str):
    if x is None:
        raise ToolError(f'no {what}')
    return x


def _glossary(ctx, a, now):
    xs = [_dump(GlossaryEntry, g) for g in _ceo(ctx).glossary()]
    term = (a.get('term') or '').strip().lower()
    if term:
        xs = [g for g in xs if term in g['key'].lower() or term in g['term'].lower()]
    return xs


def _floor(ctx, a, now):
    fid = a['floor_id']
    return dict(_dump(FloorDetail, _found(_fund(ctx).floor(fid), f'floor {fid!r}')),
                risk=_dump(FloorRisk, _fund(ctx).floor_risk(fid)),
                risk_calls=_dump(FloorRiskCalls, _fund(ctx).risk_calls(fid)))


def _trials(ctx, a, now):
    return [T.summary(t).model_dump(mode='json') for t in ctx.trials()]


def _trial(ctx, a, now):
    return _found(ctx.source.trial(a['id']), f'trial {a["id"]!r}').model_dump(mode='json')


def _events(ctx, a, now):
    n = max(1, min(EVENTS_MAX, int(a.get('limit', 20))))
    evs = sorted(ctx.source.events(), key=lambda e: e.seq, reverse=True)[:n]
    return [e.model_dump(mode='json') for e in evs]


def _lab_rooms(ctx, a, now):
    return (LabRooms(enabled=False) if ctx.lab is None else LabRooms.model_validate(ctx.lab.overview())).model_dump(
        mode='json')


def _lab_agents(ctx, a, now):
    limit = max(1, min(LAB_AGENTS_MAX, int(a.get('limit', 20))))
    if ctx.lab is None:
        return LabAgentPage(total=0, offset=0, limit=limit, counts={}, agents=[]).model_dump(mode='json')
    return _dump(LabAgentPage, ctx.lab.agents_page(room=a.get('room'), state=a.get('state'), family=a.get('family'),
                                                   sort=a.get('sort', 'validation'), limit=limit, offset=0))


def _lab_agent(ctx, a, now):
    d = ctx.lab.agent_detail(a['id']) if ctx.lab is not None else None
    return _dump(LabAgentDetail, _found(d, f'agent {a["id"]!r}'))


def _pool(ctx, a, now):
    return (PoolStats(enabled=False) if ctx.pool is None else PoolStats.model_validate(ctx.pool.stats())).model_dump(
        mode='json')


PARAM_PROPS = {
    'reserve_months': {'type': 'number', 'description': 'solvency: months of operating costs NAV must keep (0-60]'},
    'min_p_gain': {'type': 'number', 'description': 'long_hold: least posterior chance of recovering, (0, 1)'},
    'horizon_days': {'type': 'integer', 'description': 'long_hold: days from the forward start to judge recovery'},
    'limit': {'type': 'number', 'description': 'max_drawdown: a fraction (0, 1); max_gross_leverage: times NAV'},
    'symbols': {'type': 'array', 'items': {'type': 'string'}, 'description': 'symbol_ban: e.g. ["DOGEUSDT"]'},
    'families': {'type': 'array', 'items': {'type': 'string'}, 'description': 'family_ban: strategy families'},
    'monthly_usd': {'type': 'number', 'description': 'cost_budget: the monthly cap on tokens and compute, USD'},
    'text': {'type': 'string', 'description': 'note: the words shown to people and the assistant'},
}


def propose(a: dict, now: dt.datetime) -> dict:
    """A DirectiveProposal (as a dict) for a valid directive. Raises ToolError with the reason otherwise."""
    body = {k: a[k] for k in ('type', 'scope_kind', 'scope_id', 'params', 'reason', 'expires_at') if k in a}
    try:
        d = DirectiveIn.model_validate(body)
    except ValidationError as e:
        raise ToolError('; '.join(f'{".".join(str(x) for x in err["loc"]) or "directive"}: {err["msg"]}'
                                  for err in e.errors())) from None
    try:
        params = D.validate(d, now)
    except ValueError as e:
        raise ToolError(str(e)) from None
    d = d.model_copy(update={'params': params})
    return {'directive': d.model_dump(mode='json'), 'explanation': a['explanation']}


def _propose(ctx, a, now):
    return propose(a, now)


def _scope(a: dict) -> str:
    return a.get('scope_id') or a.get('scope_kind') or 'fund'


TOOLS: tuple[Tool, ...] = (
    Tool('get_headline', "The CEO's five headline indicators (runway, net cash flow, drawdown against its limit, "
         'return against the benchmark, directive compliance) with the alerts open now.', {}, (),
         lambda c, a, n: _dump(Headline, _ceo(c).headline()), lambda a: 'Read the headline'),
    Tool('get_treasury', 'The treasury: real costs by line against paper trading income, NAV, the solvency reserve '
         'and the cost ratio.', {}, (), lambda c, a, n: _dump(Treasury, _ceo(c).treasury()),
         lambda a: 'Read the treasury'),
    Tool('get_runway', 'The latest Bayesian runway forecast (median months, 80% band, chance of closing within 12 '
         'months) and how earlier nightly forecasts moved.', {}, (),
         lambda c, a, n: _dump(RunwayHistory, _ceo(c).runway()), lambda a: 'Read the runway forecast'),
    Tool('get_alerts', 'Alerts raised on the headline, most recent first.',
         {'open_only': {'type': 'boolean', 'description': 'Only alerts still open (default false)'}}, (),
         lambda c, a, n: [_dump(Alert, x) for x in _ceo(c).alerts(open_only=bool(a.get('open_only')), limit=50)],
         lambda a: 'Read the open alerts' if a.get('open_only') else 'Read the alerts'),
    Tool('get_directives', "The CEO's directives (in force, expired and revoked) and their breaches.", {}, (),
         lambda c, a, n: _dump(DirectiveState, _ceo(c).directives()), lambda a: 'Read the directives'),
    Tool('get_glossary', 'Definitions and formulas of every indicator and measure the app shows.',
         {'term': _str('Only entries whose key or term contains this text')}, (), _glossary,
         lambda a: f'Looked up {a["term"]!r} in the glossary' if a.get('term') else 'Read the glossary',
         max_items=GLOSSARY_ITEMS),
    Tool('get_fund', 'The fund overview: every floor side by side, ranked on forward paper results, the best '
         'strategies, the lab at a glance and the gate settings.', {}, (),
         lambda c, a, n: _dump(Fund, _fund(c).fund()), lambda a: 'Read the fund overview'),
    Tool('get_floor', 'One floor: its traders, its strategy leaderboard, how its supervisor splits capital, and '
         'under `risk` the positions it holds, what they put at risk and how they are hedged, and under `risk_calls` what each trader decided about its '
         'risk and why.',
         {'floor_id': _str('The floor', get_args(FloorName))}, ('floor_id',),
         _floor,
         lambda a: f'Read the {a.get("floor_id")} floor'),
    Tool('get_strategies', 'The strategy leaderboard, ranked on forward paper results (backtests never rank).',
         {'floor': _str('Only this floor', get_args(FloorName)),
          'status': _str('Only strategies in this state', get_args(StrategyStatus))}, (),
         lambda c, a, n: _dump(Leaderboard, _fund(c).leaderboard(floor=a.get('floor'), status=a.get('status'))),
         lambda a: 'Read the strategy leaderboard' + ''.join(f', {k} {a[k]}' for k in ('floor', 'status') if a.get(k))),
    Tool('get_strategy', 'One strategy: its forward paper equity, benchmark, status and who holds it.',
         {'id': _str('Strategy id')}, ('id',),
         lambda c, a, n: _dump(Strategy, _found(_fund(c).strategy(a['id']), f'strategy {a["id"]!r}')),
         lambda a: f'Read strategy {a.get("id")}'),
    Tool('get_trader', 'One trader: its style, holdings and equity.', {'id': _str('Trader id')}, ('id',),
         lambda c, a, n: _dump(Trader, _found(_fund(c).trader(a['id']), f'trader {a["id"]!r}')),
         lambda a: f'Read trader {a.get("id")}'),
    Tool('get_floor_live', 'The live trading floor: each agent\'s state, intraday exposure from live prices (an '
         'estimate; official marks are daily), the cash ledger and the risk limits and breaches.', {}, (),
         lambda c, a, n: c.floor.snapshot().model_dump(mode='json'), lambda a: 'Read the live trading floor'),
    Tool('get_trials', 'The forward paper trials of the frozen candidates, in brief.', {}, (), _trials,
         lambda a: 'Listed the trials'),
    Tool('get_trial', 'One forward paper trial: its equity, benchmark and caveats.', {'id': _str('Trial id')},
         ('id',), _trial, lambda a: f'Read trial {a.get("id")}'),
    Tool('get_events', 'The latest events (trades, breaches, alerts, refreshes), newest first.',
         {'limit': _int(f'How many, 1 to {EVENTS_MAX} (default 20)')}, (), _events,
         lambda a: f'Read the latest {a.get("limit", 20)} events'),
    Tool('get_lab_rooms', "The lab's rooms of trainee agents: agents by state, trials, gate verdicts and "
         'graduations. Backtest numbers only.', {}, (), _lab_rooms, lambda a: 'Read the lab rooms'),
    Tool('get_lab_agents', 'Trainee agents, a page at a time. Sorting by a backtest score finds agents; it is not '
         'a ranking.',
         {'room': _str('Only this room'), 'state': _str('Only agents in this state'),
          'family': _str('Only this strategy family'), 'sort': _str('Sort order (default validation)', LAB_SORTS),
          'limit': _int(f'How many, 1 to {LAB_AGENTS_MAX} (default 20)')}, (), _lab_agents,
         lambda a: 'Listed trainee agents' + ''.join(f', {k} {a[k]}' for k in ('room', 'state', 'family') if a.get(k))),
    Tool('get_lab_agent', 'One trainee agent: training curve, best candidates, gate verdicts and recent trials.',
         {'id': _str('Agent id')}, ('id',), _lab_agent, lambda a: f'Read trainee agent {a.get("id")}'),
    Tool('get_pool', "The lab's job pool: workers, jobs per room and the headroom readings that size it.", {}, (),
         _pool, lambda a: 'Read the job pool'),
    Tool('propose_directive', 'PROPOSE a directive for the CEO to confirm. It is checked like a real one but never '
         'issued: the CEO confirms it in the app. Use it only when the CEO asks for a rule or a change of policy.',
         {'type': _str('Directive type', tuple(D.SCOPES)),
          'scope_kind': _str('What it applies to (default fund)', ('fund', 'floor', 'trader', 'strategy', 'room')),
          'scope_id': _str('The floor, trader, strategy or room id; omit for the fund'),
          'params': {'type': 'object', 'properties': PARAM_PROPS, 'required': [], 'additionalProperties': False,
                     'description': 'Only the parameters the type takes'},
          'reason': _str("The CEO's reason, in the CEO's own words"),
          'expires_at': _str('Optional expiry, ISO 8601 with a time zone'),
          'explanation': _str('What the directive will do, for the CEO, in one or two sentences')},
         ('type', 'params', 'reason', 'explanation'), _propose,
         lambda a: f'Proposed a {a.get("type")} directive for {_scope(a)}', writes=True),
)
TOOLS = tuple(sorted(TOOLS, key=lambda t: t.name))
BY_NAME = {t.name: t for t in TOOLS}


def specs() -> list[dict]:
    """The ToolSpec list (GET /api/tools and MCP), sorted by name."""
    return [{'name': t.name, 'description': t.description, 'input_schema': t.schema(), 'writes': t.writes}
            for t in TOOLS]


def api_tools() -> list[dict]:
    """The tool definitions for the Claude API: strict, in a fixed order, so the prompt prefix caches."""
    return [{'name': t.name, 'description': t.description, 'input_schema': t.schema(), 'strict': True}
            for t in TOOLS]


# -- argument checks (MCP clients and the model are checked alike)

def _check(schema: dict, value: Any, where: str) -> None:
    t = schema.get('type')
    ok = {'string': lambda v: isinstance(v, str),
          'integer': lambda v: isinstance(v, int) and not isinstance(v, bool),
          'number': lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
          'boolean': lambda v: isinstance(v, bool),
          'array': lambda v: isinstance(v, list),
          'object': lambda v: isinstance(v, dict)}[t](value)
    if not ok:
        raise ToolError(f'{where}: expected {"an" if t[0] in "aeiou" else "a"} {t}')
    if 'enum' in schema and value not in schema['enum']:
        raise ToolError(f'{where}: {value!r} is not one of {", ".join(schema["enum"])}')
    if t == 'array':
        for i, v in enumerate(value):
            _check(schema['items'], v, f'{where}[{i}]')
    if t == 'object':
        props = schema.get('properties', {})
        extra = sorted(set(value) - set(props))
        if extra and schema.get('additionalProperties') is False:
            raise ToolError(f'{where}: unknown argument(s) {", ".join(extra)}')
        missing = [k for k in schema.get('required', []) if k not in value]
        if missing:
            raise ToolError(f'{where}: missing argument(s) {", ".join(missing)}')
        for k, v in value.items():
            if k in props and v is not None:
                _check(props[k], v, k if where == 'arguments' else f'{where}.{k}')


def call(ctx: Any, name: str, args: Any, now: dt.datetime) -> Result:
    """Run one tool. Never raises: a failure is a Result with ok=False and the reason in words."""
    tool = BY_NAME.get(name)
    if tool is None:
        return Result(False, f'unknown tool {name!r}', f'Asked for an unknown tool {name!r}')
    a = args if isinstance(args, dict) else {}
    summary = name
    try:
        summary = tool.summary(a)
        if not isinstance(args, dict):
            raise ToolError('arguments: expected an object')
        _check(tool.schema(), a, 'arguments')
        a = {k: v for k, v in a.items() if v is not None}
        data = tool.run(ctx, a, now)
    except ToolError as e:
        return Result(False, str(e), summary)
    except Exception as e:  # noqa: BLE001 - a tool's failure goes back to the model, not up as a 500
        return Result(False, f'{name} failed: {type(e).__name__}', summary)
    if tool.writes:
        return Result(True, json.dumps({'status': PROPOSED, 'proposal': data}, ensure_ascii=False), summary, data)
    return Result(True, render(data, tool.max_items), summary)
