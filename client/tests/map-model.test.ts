import { test, describe } from 'node:test';
import assert from 'node:assert';
import type {
  DirectiveState,
  FloorDetail,
  FloorSummary,
  ForwardStats,
  Fund,
  Headline,
  Indicator,
  RunwayHistory,
  StrategySummary,
  TraderSummary,
  Treasury,
} from '../../contract/types.ts';
import {
  buildMap,
  currentDrawdown,
  health,
  nodeStatusLabel,
  toggle,
  visibleLevels,
  type MapData,
  type MapNode,
} from '../src/services/map-model.ts';

const fwd = (over: Partial<ForwardStats> = {}): ForwardStats => ({
  days: 30,
  return_pct: 2,
  sharpe: 1.1,
  max_drawdown: 0.02,
  vs_benchmark_pct: 1,
  trades: 4,
  ...over,
});

const ind = (key: Indicator['key'], label: string, status: Indicator['status'] = 'ok'): Indicator => ({
  key,
  label,
  value: 1,
  value_text: `${label} value`,
  detail: `${label} detail`,
  status,
  trend: null,
  better: 'up',
  paper: true,
  glossary: key,
  link: `/${key}`,
});

const HEADLINE: Headline = {
  as_of: '2026-12-15',
  paper_note: 'Trading income is paper; costs are real.',
  alerts: [],
  indicators: [
    ind('runway', 'Runway', 'warn'),
    ind('net_cash_flow', 'Net cash flow, 30 days', 'critical'),
    ind('drawdown', 'Drawdown against the limit'),
    ind('return_vs_benchmark', 'Return after costs vs benchmark'),
    ind('directives', 'Directive compliance', 'unknown'),
  ],
};

const TREASURY: Treasury = {
  as_of: '2026-12-15',
  nav: 20000,
  liquid: 20000,
  reserve_required: 0,
  reserve_months: 6,
  costs: [
    { kind: 'hosting', label: 'Hosting', monthly: 50, last_30d: 49, source: 'config' },
    { kind: 'salary', label: 'CEO salary', monthly: 1000, last_30d: 1000, source: 'config' },
  ],
  costs_monthly: 1050,
  income_30d: 300,
  costs_30d: 1049,
  net_cash_flow_30d: -749,
  cost_ratio: 0.6,
  breakeven_return_pct: 63,
  cash_flow: [],
  paper_note: 'paper',
};

const RUNWAY: RunwayHistory = {
  latest: {
    run_at: '2026-12-15T00:00:00Z',
    horizon_months: 24,
    median_months: 14,
    p10_months: 8,
    p90_months: null,
    p_close_12m: 0.18,
    evidence_days: 13,
    paths: 2000,
    seed: 0,
    prior: 'p',
    band: [],
    note: 'n',
  },
  history: [],
};

const DIRECTIVES: DirectiveState = {
  directives: [
    { type: 'solvency', scope_kind: 'fund', scope_id: null, params: {}, reason: 'pay the bills', expires_at: null, id: 1, issued_at: '2026-12-10T00:00:00Z', revoked_at: null, active: true, enforced: true, summary: 'Keep six months of costs liquid' },
    { type: 'note', scope_kind: 'fund', scope_id: null, params: {}, reason: 'fyi', expires_at: null, id: 2, issued_at: '2026-12-10T00:00:00Z', revoked_at: null, active: true, enforced: false, summary: 'Prefer long holds' },
    { type: 'max_drawdown', scope_kind: 'fund', scope_id: null, params: {}, reason: 'old', expires_at: null, id: 3, issued_at: '2026-12-01T00:00:00Z', revoked_at: '2026-12-02T00:00:00Z', active: false, enforced: true, summary: 'Revoked one' },
  ],
  breaches: [
    { id: 7, directive_id: 1, ts: '2026-12-15T00:00:00Z', message: 'Liquid capital under the reserve', cleared_at: null },
    { id: 6, directive_id: 1, ts: '2026-12-14T00:00:00Z', message: 'An old breach', cleared_at: '2026-12-14T06:00:00Z' },
  ],
};

const floorSummary = (id: FloorSummary['id'], name: string, over: Partial<FloorSummary> = {}): FloorSummary => ({
  id,
  name,
  description: '',
  rank: 1,
  capital: 10000,
  equity_now: 10100,
  forward: fwd(),
  strategies: 2,
  active_strategies: 1,
  traders: 1,
  best_strategy: null,
  spark: [1, 1.01],
  ...over,
});

const FUND = {
  as_of: '2026-12-15',
  capital: 20000,
  equity_now: 20200,
  forward: fwd(),
  floors: [floorSummary('directional', 'Directional'), floorSummary('market_neutral', 'Market-neutral', { rank: 2 })],
  curves: [],
  top_strategies: [],
  lab: {} as Fund['lab'],
  tuning: [],
} satisfies Fund;

const strat = (id: string, over: Partial<StrategySummary> = {}): StrategySummary => ({
  id,
  name: `Strategy ${id}`,
  floor: 'directional',
  family: 'trend',
  source: 'seed',
  discovered_by: 'velez-agent',
  symbols: ['BTCUSDT'],
  params_summary: '',
  frozen_on: '2026-12-01',
  forward_start: '2026-12-01',
  status: 'active',
  rank: 1,
  forward: fwd(),
  backtest: { window_start: null, window_end: null, sharpe: null, return_pct: null, trades: null, deflated_sharpe: null, n_trials: null } as unknown as StrategySummary['backtest'],
  traders: 1,
  spark: [1, 1.02],
  ...over,
});

const trader = (id: string, over: Partial<TraderSummary> = {}): TraderSummary => ({
  id,
  name: `Trader ${id}`,
  floor: 'directional',
  style: 'top1',
  style_description: '',
  capital: 5000,
  capital_share: 0.5,
  equity_now: 5100,
  forward: fwd(),
  holdings: [{ strategy_id: 'good', strategy_name: 'Strategy good', weight: 1 }],
  spark: [1, 1.02],
  ...over,
});

const DETAIL: FloorDetail = {
  ...floorSummary('directional', 'Directional'),
  equity: [],
  supervisor: { rule: '', last_rebalance: null, next_rebalance: null } as unknown as FloorDetail['supervisor'],
  leaderboard: [
    strat('good'),
    strat('near', { spark: [1, 1.2, 1.06] }), // 11.7% below its peak: over half of 20%
    strat('trailing', { forward: fwd({ vs_benchmark_pct: -3 }) }),
    strat('prob', { status: 'probation' }),
    strat('gone', { status: 'retired', rank: null }),
    strat('warm', { status: 'warming_up', rank: null, forward: fwd({ days: 3, sharpe: null }) }),
  ],
  traders_list: [trader('t-good'), trader('t-warm', { forward: fwd({ days: 5 }) }), trader('t-cash', { holdings: [] })],
};

const data = (over: Partial<MapData> = {}): MapData => ({
  headline: HEADLINE,
  treasury: TREASURY,
  runway: RUNWAY,
  directives: DIRECTIVES,
  fund: FUND,
  floors: {},
  limits: { max_gross_leverage: 3, max_trial_drawdown: 0.2, max_floor_drawdown: 0.1 },
  minDays: 14,
  ...over,
});

const child = (n: MapNode, label: string | RegExp): MapNode => {
  const c = (n.children ?? []).find((x) => (typeof label === 'string' ? x.label === label : label.test(x.label)));
  assert.ok(c, `no child ${label} under ${n.label}: ${(n.children ?? []).map((x) => x.label).join(', ')}`);
  return c;
};

describe('map model: health from the server rules', () => {
  const rules = { drawdownLimit: 0.2, minDays: 14 };

  test('the server status decides first: probation and retired are red, warming up is grey', () => {
    assert.strictEqual(health({ status: 'probation', days: 30, drawdown: 0, vsBenchmark: 5 }, rules).health, 'red');
    assert.strictEqual(health({ status: 'retired', days: 30, drawdown: 0, vsBenchmark: 5 }, rules).health, 'red');
    assert.strictEqual(health({ status: 'warming_up', days: 3, drawdown: 0.5, vsBenchmark: -5 }, rules).health, 'grey');
  });

  test('past the limit is breached (red); over half of it or trailing buy-and-hold is orange', () => {
    assert.strictEqual(health({ status: 'active', days: 30, drawdown: 0.21, vsBenchmark: 1 }, rules).health, 'red');
    assert.strictEqual(health({ status: 'active', days: 30, drawdown: 0.11, vsBenchmark: 1 }, rules).health, 'orange');
    assert.strictEqual(health({ status: 'active', days: 30, drawdown: 0.1, vsBenchmark: 1 }, rules).health, 'green');
    assert.strictEqual(health({ status: 'active', days: 30, drawdown: 0, vsBenchmark: -0.1 }, rules).health, 'orange');
    assert.strictEqual(health({ status: 'active', days: 30, drawdown: 0, vsBenchmark: null }, rules).health, 'green');
  });

  test('without a status (traders, floors), fewer forward days than min_days is warming up', () => {
    assert.strictEqual(health({ days: 13, drawdown: 0, vsBenchmark: 1 }, rules).health, 'grey');
    assert.strictEqual(health({ days: 14, drawdown: 0, vsBenchmark: 1 }, rules).health, 'green');
    assert.strictEqual(health({ days: 13, drawdown: 0.3, vsBenchmark: 1 }, rules).health, 'red');
  });

  test('without a limit from the server, drawdown decides nothing', () => {
    const r = health({ status: 'active', days: 30, drawdown: 0.9, vsBenchmark: 1 }, { drawdownLimit: null, minDays: 14 });
    assert.strictEqual(r.health, 'green');
  });

  test('every health has a reason in words', () => {
    assert.match(health({ status: 'probation', days: 30, drawdown: 0, vsBenchmark: 1 }, rules).reason, /probation/i);
    assert.match(health({ status: 'active', days: 30, drawdown: 0.11, vsBenchmark: 1 }, rules).reason, /half/i);
    assert.match(health({ status: 'active', days: 30, drawdown: 0, vsBenchmark: -1 }, rules).reason, /buy-and-hold/i);
  });

  test('current drawdown is the fall from the peak of the forward curve; empty falls back', () => {
    assert.ok(Math.abs(currentDrawdown([1, 1.2, 0.9], null)! - 0.25) < 1e-12);
    assert.strictEqual(currentDrawdown([1, 1.1], 0.3), 0);
    assert.strictEqual(currentDrawdown([], 0.3), 0.3);
    assert.strictEqual(currentDrawdown([], null), null);
  });
});

describe('map model: the tree', () => {
  test('the root holds the five headline indicators in order, with their status and link', () => {
    const root = buildMap(data());
    assert.deepStrictEqual(
      root.children!.map((n) => [n.label, n.status, n.href, n.glossary]),
      HEADLINE.indicators.map((i) => [i.label, i.status, i.link, i.glossary])
    );
    assert.strictEqual(root.children![0].value_text, 'Runway value');
    assert.strictEqual(nodeStatusLabel(root.children![0]), 'Watch');
    assert.strictEqual(nodeStatusLabel(root.children![4]), 'Unknown');
  });

  test('node ids are unique across the tree', () => {
    const d = data({ floors: { directional: DETAIL } });
    const ids: string[] = [];
    const walk = (n: MapNode) => {
      ids.push(n.id);
      for (const c of n.children ?? []) walk(c);
    };
    walk(buildMap(d));
    assert.strictEqual(new Set(ids).size, ids.length);
  });

  test('runway opens into net cash flow, costs, the forecast and the evidence', () => {
    const runway = buildMap(data()).children![0];
    const cash = child(runway, 'Net cash flow, 30 days');
    assert.strictEqual(cash.value_text, '−$749');
    assert.strictEqual(cash.status, 'critical');
    const costs = child(runway, 'Costs per month');
    assert.strictEqual(costs.value_text, '$1,050');
    assert.deepStrictEqual(costs.children!.map((c) => [c.label, c.value_text]), [
      ['Hosting', '$50'],
      ['CEO salary', '$1,000'],
    ]);
    assert.strictEqual(child(runway, 'Median runway').value_text, '14 months (8 to more than 24)');
    assert.strictEqual(child(runway, 'Chance of closing within 12 months').value_text, '18%');
    assert.strictEqual(child(runway, 'Chance of closing within 12 months').glossary, 'p_close_12m');
    assert.strictEqual(child(runway, 'Evidence').value_text, '13 forward paper days');
  });

  test('without a forecast, runway says so instead of a number', () => {
    const runway = buildMap(data({ runway: { latest: null, history: [] } })).children![0];
    const f = child(runway, 'Median runway');
    assert.strictEqual(f.value_text, 'Not forecast yet');
    assert.strictEqual(f.status, 'unknown');
  });

  test('net cash flow opens into paper income and each cost line over 30 days', () => {
    const cash = buildMap(data()).children![1];
    assert.deepStrictEqual(cash.children!.map((c) => [c.label, c.value_text]), [
      ['Income, 30 days (paper)', '$300'],
      ['Hosting', '$49'],
      ['CEO salary', '$1,000'],
    ]);
  });

  test('drawdown opens into the floors, each with its drawdown against the floor limit', () => {
    const fund = { ...FUND, floors: [floorSummary('directional', 'Directional', { spark: [1, 1.1, 1.0] }), FUND.floors[1]] };
    const dd = buildMap(data({ fund })).children![2];
    const dir = child(dd, 'Directional');
    assert.match(dir.value_text, /^9\.09% below its peak/);
    assert.strictEqual(dir.status, 'warn'); // 9.1% is over half of the 10% floor limit
    assert.strictEqual(dir.href, '/floors/directional');
    assert.strictEqual(child(dd, 'Market-neutral').status, 'ok');
  });

  test('a floor needs its detail: lazy until loaded, then strategy and trader clusters by health', () => {
    const ret = buildMap(data()).children![3];
    const lazy = child(ret, 'Directional');
    assert.strictEqual(lazy.children, null);
    assert.deepStrictEqual(lazy.lazy, { floor: 'directional' });

    const floor = child(buildMap(data({ floors: { directional: DETAIL } })).children![3], 'Directional');
    assert.strictEqual(floor.lazy, null);
    assert.deepStrictEqual(
      floor.children!.map((c) => [c.label, c.value_text, c.status, c.group]),
      [
        ['Strategies on probation, retired or breached', '2 strategies', 'critical', 'strategies'],
        ['Strategies near a limit', '2 strategies', 'warn', 'strategies'],
        ['Strategies doing well', '1 strategy', 'ok', 'strategies'],
        ['Strategies warming up', '1 strategy', 'warming', 'strategies'],
        ['Traders doing well', '2 traders', 'ok', 'traders'],
        ['Traders warming up', '1 trader', 'warming', 'traders'],
      ]
    );
    const near = child(floor, 'Strategies near a limit');
    assert.deepStrictEqual(near.children!.map((s) => s.label), ['Strategy near', 'Strategy trailing']);
    assert.strictEqual(near.children![0].href, '/strategies/near');
    assert.strictEqual(near.children![0].health, 'orange');
    assert.match(near.children![0].value_text, /\+2\.00%/);
    assert.strictEqual(near.children![0].children, null);
  });

  test('a trader shows its holdings, links to its page and opens into the strategies it holds', () => {
    const floor = child(buildMap(data({ floors: { directional: DETAIL } })).children![3], 'Directional');
    const traders = child(floor, 'Traders doing well');
    const t = child(traders, 'Trader t-good');
    assert.strictEqual(t.href, '/traders/t-good');
    assert.match(t.detail, /Strategy good 100\.0%/);
    assert.deepStrictEqual(t.children!.map((c) => [c.label, c.href]), [['Strategy good', '/strategies/good']]);
    const cash = child(traders, 'Trader t-cash');
    assert.match(cash.detail, /Cash/);
    assert.strictEqual(cash.children, null);
  });

  test('directives open into each active directive and each open breach', () => {
    const d = buildMap(data()).children![4];
    assert.deepStrictEqual(
      d.children!.map((c) => [c.label, c.status]),
      [
        ['Breach: Liquid capital under the reserve', 'critical'],
        ['Solvency', 'critical'],
        ['Note', 'unknown'],
      ]
    );
    assert.strictEqual(d.children![1].value_text, 'Keep six months of costs liquid');
    assert.ok(d.children!.every((c) => c.href === '/ceo/directives'));
  });

  test('with no directive in force the directives node is empty, not missing', () => {
    const d = buildMap(data({ directives: { directives: [], breaches: [] } })).children![4];
    assert.deepStrictEqual(d.children, []);
  });

  test('missing treasury, fund or directives leave the indicator with no children rather than made-up ones', () => {
    const root = buildMap(data({ treasury: null, fund: null, directives: null }));
    assert.deepStrictEqual(root.children![1].children, []);
    assert.deepStrictEqual(root.children![2].children, []);
    assert.deepStrictEqual(root.children![4].children, []);
  });
});

describe('map model: expanding and folding', () => {
  const root = buildMap(data({ floors: { directional: DETAIL } }));
  const ret = root.children![3].id;
  const dir = child(root.children![3], 'Directional').id;

  test('toggle opens a node at its level and closes everything below; again folds it', () => {
    assert.deepStrictEqual(toggle([], 0, ret), [ret]);
    assert.deepStrictEqual(toggle([ret], 1, dir), [ret, dir]);
    assert.deepStrictEqual(toggle([ret, dir], 0, ret), []);
    assert.deepStrictEqual(toggle([ret, dir], 0, root.children![0].id), [root.children![0].id]);
    assert.deepStrictEqual(toggle([ret, dir], 1, dir), [ret]);
  });

  test('visible levels follow the expanded path; unknown ids are dropped', () => {
    const v = visibleLevels(root, [ret, dir, 'nope']);
    assert.deepStrictEqual(v.path, [ret, dir]);
    assert.strictEqual(v.levels.length, 3);
    assert.strictEqual(v.levels[0].parent, null);
    assert.strictEqual(v.levels[1].parent!.id, ret);
    assert.strictEqual(v.levels[2].parent!.id, dir);
    assert.strictEqual(v.levels[2].nodes.length, 6);
  });

  test('a lazy node stays on the path with no level below it yet', () => {
    const lazyRoot = buildMap(data());
    const v = visibleLevels(lazyRoot, [ret, dir]);
    assert.deepStrictEqual(v.path, [ret, dir]);
    assert.strictEqual(v.levels.length, 2);
    assert.deepStrictEqual(v.pending, { floor: 'directional' });
  });

  test('a leaf cannot be on the path', () => {
    const runway = root.children![0];
    const leaf = child(runway, 'Evidence');
    assert.deepStrictEqual(visibleLevels(root, [runway.id, leaf.id]).path, [runway.id]);
  });
});
