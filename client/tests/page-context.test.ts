import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { DirectiveState, FloorDetail, Fund, Headline, Indicator, Strategy, Trader, Treasury } from '../../contract/types.ts';
import {
  ceoPart,
  directivesPart,
  floorDetailPart,
  fundPart,
  kpiNumbers,
  mergeContext,
  routeBase,
  seedTrialsPart,
  strategyPart,
  tileNumbers,
  traderPart,
  treasuryPart,
  trialsPart,
  unavailablePart,
} from '../src/services/page-context.ts';
import { kpis } from '../src/services/home-view.ts';
import { trialListRow } from '../src/services/trial-view.ts';
import { fundTiles } from '../src/services/page-views.ts';
import { trials } from './fixtures/paper-trials.ts';

const ROUTES = [
  '/',
  '/ceo',
  '/ceo/treasury',
  '/ceo/runway',
  '/ceo/directives',
  '/floor',
  '/floors/directional',
  '/strategies',
  '/strategies/s1',
  '/traders/t1',
  '/trainees',
  '/trainees/a1',
  '/trials',
  '/trials/x',
  '/risk',
  '/events',
];

describe('routeBase', () => {
  test('every route has a title and a one-sentence purpose', () => {
    for (const path of ROUTES) {
      const c = routeBase(path);
      assert.strictEqual(c.path, path);
      assert.ok(c.title.length > 0, path);
      assert.match(c.purpose, /\.$/, path);
      assert.deepStrictEqual([c.numbers, c.entities], [[], []]);
    }
  });

  test('a route with an id names it; an unknown path is not found', () => {
    assert.match(routeBase('/floors/market_neutral').purpose, /market_neutral/);
    assert.strictEqual(routeBase('/nowhere').title, 'Page not found');
  });

  test('pages about trading say the figures are paper', () => {
    assert.ok(routeBase('/').notes.some((n) => /paper/i.test(n)));
  });

  test('the path drops the query string', () => {
    assert.strictEqual(routeBase('/strategies?floor=directional').path, '/strategies');
  });
});

describe('mergeContext', () => {
  test('parts add numbers, entities, links and notes in order; later titles win; duplicates are dropped', () => {
    const base = routeBase('/ceo');
    const c = mergeContext(base, [
      { title: 'A', numbers: [{ label: 'x', value_text: '1', value: 1, unit: null, kind: 'count', glossary: null }], links: [{ label: 'T', href: '/ceo/treasury' }] },
      { as_of: '2026-12-15', notes: ['n'], links: [{ label: 'T again', href: '/ceo/treasury' }], entities: [{ kind: 'floor', id: 'd', name: 'D', link: null }] },
    ]);
    assert.strictEqual(c.title, 'A');
    assert.strictEqual(c.as_of, '2026-12-15');
    assert.strictEqual(c.numbers.length, 1);
    assert.strictEqual(c.links.filter((l) => l.href === '/ceo/treasury').length, 1);
    assert.deepStrictEqual(c.entities.map((e) => e.id), ['d']);
    assert.ok(c.notes.includes('n'));
  });
});

describe('numbers from views', () => {
  test('tileNumbers keeps the shown text and the number behind it', () => {
    const f = { as_of: null, capital: 100, equity_now: 110, forward: { days: 1, return_pct: 10, sharpe: null, max_drawdown: 0, vs_benchmark_pct: null, trades: 0 } } as unknown as Fund;
    const n = tileNumbers(fundTiles(f));
    assert.deepStrictEqual(n[0], { label: 'Fund equity', value_text: '$110', value: 110, unit: 'USD', kind: 'forward_paper', glossary: 'equity' });
    assert.strictEqual(n[2].value_text, '—');
  });

  test('kpiNumbers labels the home KPI row as forward paper', () => {
    const n = kpiNumbers(kpis(trials, null), 'forward_paper');
    assert.deepStrictEqual(n.map((x) => x.value_text), kpis(trials, null).map((k) => k.value));
    assert.ok(n.every((x) => x.kind === 'forward_paper' && x.value === null));
  });
});

const ind = (over: Partial<Indicator>): Indicator => ({
  key: 'runway',
  label: 'Runway',
  value: 14,
  value_text: ' 14 months ',
  detail: 'd',
  status: 'ok',
  trend: null,
  better: 'up',
  paper: true,
  glossary: 'runway',
  link: '/ceo/runway',
  ...over,
});

describe('ceoPart', () => {
  const h: Headline = {
    as_of: '2026-12-15T00:00:00Z',
    indicators: [ind({}), ind({ key: 'net_cash_flow', label: 'Net cash flow', value: null, value_text: '', paper: false, glossary: 'net_cash_flow', link: '/ceo/treasury' })],
    alerts: [{ id: 3, ts: '2026-12-15T00:00:00Z', level: 'critical', indicator: 'runway', message: 'Runway short', cleared_at: null }],
    paper_note: 'Income is paper; costs are real.',
  };
  const dirs: DirectiveState = {
    directives: [
      { id: 1, type: 'note', scope_kind: 'fund', scope_id: null, params: {}, reason: 'r', expires_at: null, issued_at: '2026-12-01T00:00:00Z', revoked_at: null, active: true, enforced: false, summary: 's' },
    ],
    breaches: [],
  };

  test('each indicator as the tile shows it, with its status, link and the paper note', () => {
    const p = ceoPart(h, { state: 'offline' }, { state: 'ok', data: dirs });
    assert.deepStrictEqual(
      p.numbers!.map((n) => [n.label, n.value_text, n.kind, n.glossary]),
      [
        ['Runway', '14 months', 'estimate', 'runway'],
        ['Net cash flow', 'unknown', 'real', 'net_cash_flow'],
        ['Directives in force', '1', 'count', null],
      ]
    );
    assert.ok(p.links!.some((l) => l.href === '/ceo/runway'));
    assert.ok(p.notes!.includes('Income is paper; costs are real.'));
    assert.ok(p.notes!.some((n) => /Floors unknown/.test(n)));
    assert.deepStrictEqual(p.entities!.map((e) => [e.kind, e.id]), [['alert', '3'], ['directive', '1']]);
    assert.strictEqual(p.as_of, '2026-12-15T00:00:00Z');
  });
});

describe('treasuryPart', () => {
  test('the stats with paper and real kept apart', () => {
    const t = { as_of: null, nav: 1, liquid: 1, reserve_required: 0, reserve_months: 6, costs: [], costs_monthly: 0, income_30d: 0, costs_30d: 0, net_cash_flow_30d: 0, cost_ratio: null, breakeven_return_pct: null, cash_flow: [], paper_note: 'pn' } as Treasury;
    const p = treasuryPart(t);
    assert.deepStrictEqual(p.numbers!.filter((n) => n.kind === 'real').map((n) => n.label), ['Costs', 'Reserve required']);
    assert.ok(p.notes!.includes('pn'));
  });
});

describe('directivesPart', () => {
  test('each directive as an entity with its summary', () => {
    const p = directivesPart({
      directives: [{ id: 4, type: 'solvency', scope_kind: 'fund', scope_id: null, params: { months: 6 }, reason: 'pay bills', expires_at: null, issued_at: '2026-12-01T00:00:00Z', revoked_at: null, active: true, enforced: true, summary: 'Keep 6 months liquid' }],
      breaches: [{ id: 1, directive_id: 4, ts: '2026-12-02T00:00:00Z', message: 'short', cleared_at: null }],
    });
    assert.deepStrictEqual(p.entities![0], { kind: 'directive', id: '4', name: '#4 Solvency: Keep 6 months liquid (Active)', link: '/ceo/directives' });
    assert.ok(p.notes!.some((n) => /1 breach open/.test(n)));
  });
});

const forward = { days: 20, return_pct: 3.2, sharpe: 1.2, max_drawdown: 0.08, vs_benchmark_pct: 1, trades: 3 };

describe('pool parts', () => {
  test('fundPart: tiles and each floor as an entity with a link', () => {
    const f = { as_of: null, capital: 1, equity_now: 1, forward, floors: [{ id: 'directional', name: 'Directional', rank: 1, forward, equity_now: 5, best_strategy: null }], top_strategies: [{ id: 's1', name: 'S one' }] } as unknown as Fund;
    const p = fundPart(f);
    assert.strictEqual(p.numbers!.length, 5);
    assert.deepStrictEqual(p.entities!.map((e) => [e.kind, e.id, e.link]), [
      ['floor', 'directional', '/floors/directional'],
      ['strategy', 's1', '/strategies/s1'],
    ]);
  });

  test('floorDetailPart: names the floor, its traders and strategies', () => {
    const f = { id: 'directional', name: 'Directional', description: 'd', capital: 1, equity_now: 1, forward, strategies: 1, active_strategies: 1, traders: 1, traders_list: [{ id: 't1', name: 'Tess' }], leaderboard: [{ id: 's1', name: 'S one' }], supervisor: { rule: 'rule text' } } as unknown as FloorDetail;
    const p = floorDetailPart(f);
    assert.strictEqual(p.title, 'Directional');
    assert.deepStrictEqual(p.entities!.map((e) => e.link), ['/floors/directional', '/traders/t1', '/strategies/s1']);
    assert.ok(p.notes!.some((n) => n.includes('rule text')));
  });

  test('strategyPart: forward tiles, backtest figures labelled backtest', () => {
    const s = { id: 's1', name: 'S one', floor: 'directional', rank: 2, status: 'active', forward_start: '2026-12-01', forward, backtest: { sharpe: 1.5, return_pct: 12, trades: 40, deflated_sharpe: 0.9, n_trials: 200, window_start: null, window_end: null }, held_by: [{ id: 't1', name: 'Tess', weight: 0.5 }] } as unknown as Strategy;
    const p = strategyPart(s);
    const bt = p.numbers!.filter((n) => n.kind === 'backtest');
    assert.deepStrictEqual(bt.map((n) => [n.label, n.value_text]), [
      ['Backtest Sharpe', '1.50'],
      ['Backtest return', '+12.00%'],
    ]);
    assert.deepStrictEqual(p.entities!.map((e) => e.id), ['s1', 'directional', 't1']);
  });

  test('traderPart: holdings are strategies with links', () => {
    const t = { id: 't1', name: 'Tess', floor: 'directional', capital: 1, capital_share: 0.5, equity_now: 1, forward, holdings: [{ strategy_id: 's1', strategy_name: 'S one', weight: 1 }], style: 'top1', style_description: 'best one' } as unknown as Trader;
    const p = traderPart(t);
    assert.strictEqual(p.numbers!.length, 6);
    assert.deepStrictEqual(p.entities!.map((e) => e.id), ['t1', 'directional', 's1']);
  });
});

describe('trial parts', () => {
  test('seedTrialsPart: the KPI row and a trial entity each', () => {
    const p = seedTrialsPart(trials, null);
    assert.strictEqual(p.numbers!.length, 4);
    assert.deepStrictEqual(p.entities!.map((e) => e.id), trials.map((t) => t.id));
  });

  test('trialsPart: each trial return as the table shows it', () => {
    const p = trialsPart(trials);
    assert.deepStrictEqual(
      p.numbers!.filter((n) => n.label.endsWith('return')).map((n) => n.value_text),
      trials.map((t) => trialListRow(t).ret)
    );
  });
});

describe('unavailablePart', () => {
  test('the message the page shows becomes a note', () => {
    assert.deepStrictEqual(unavailablePart({ title: 'T', text: 'X' }).notes, ['No data shown: T. X']);
  });
});

describe('more page parts', () => {
  test('runwayPart: the tiles as shown, the note and the prior; no forecast says so', async () => {
    const { runwayPart } = await import('../src/services/page-context.ts');
    const { runwayTiles } = await import('../src/services/page-views.ts');
    const f = { run_at: '2026-12-15T02:00:00Z', horizon_months: 36, median_months: 14.2, p10_months: 6, p90_months: null, p_close_12m: 0.3, evidence_days: 20, paths: 1000, seed: 1, prior: 'weak', band: [], note: 'wide band' };
    const p = runwayPart({ latest: f, history: [] } as never);
    assert.deepStrictEqual(p.numbers!.map((n) => n.value_text), runwayTiles(f as never).map((t) => t.value));
    assert.strictEqual(p.numbers![0].kind, 'estimate');
    assert.ok(p.notes!.includes('wide band'));
    assert.match(runwayPart({ latest: null, history: [] }).notes![0], /No runway forecast/);
  });

  test('leaderboardPart: each strategy return as the table shows it', async () => {
    const { leaderboardPart } = await import('../src/services/page-context.ts');
    const s = { id: 's1', name: 'S one', floor: 'directional', family: 'trend', source: 'seed', discovered_by: null, symbols: [], params_summary: '', frozen_on: '', forward_start: '', status: 'active', rank: 1, forward, backtest: { sharpe: null, return_pct: null, trades: null, deflated_sharpe: null, n_trials: null, window_start: null, window_end: null }, traders: 1, spark: [] };
    const p = leaderboardPart({ floor: null, ranked_on: 'forward Sharpe', min_days: 14, total: 1, ranked_total: 1, offset: 0, limit: 100, strategies: [s as never] } as Parameters<typeof leaderboardPart>[0]);
    assert.deepStrictEqual(p.numbers!.map((n) => [n.label, n.value_text]), [['S one forward return', '+3.20%']]);
    assert.deepStrictEqual(p.entities!.map((e) => e.link), ['/strategies/s1']);
  });

  test('riskPart and trialPart use the rendered figures', async () => {
    const { riskPart, trialPart } = await import('../src/services/page-context.ts');
    const { riskKpis } = await import('../src/services/risk-view.ts');
    assert.deepStrictEqual(riskPart(trials).numbers!.map((n) => n.value_text), riskKpis(trials).map((k) => k.value));
    const t = trialPart(trials[0]);
    assert.strictEqual(t.title, trials[0].name);
    const { trialKpis } = await import('../src/services/trial-view.ts');
    assert.deepStrictEqual(t.numbers!.map((n) => n.value_text), trialKpis(trials[0]).map((k) => k.value));
  });
});
