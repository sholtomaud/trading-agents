import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { FloorDetail, Fund, RunwayForecast, Strategy, Trader, Treasury } from '../../contract/types.ts';
import {
  floorTiles,
  fundTiles,
  runwayTiles,
  strategyTiles,
  traderTiles,
  treasuryCashStats,
  treasurySolvencyStats,
} from '../src/services/page-views.ts';

const forward = { days: 20, return_pct: 3.2, sharpe: 1.234, max_drawdown: 0.08, vs_benchmark_pct: -1.25, trades: 7 };

const fund = {
  as_of: '2026-12-15T00:00:00Z',
  capital: 100000,
  equity_now: 103200,
  forward,
  floors: [],
  curves: [],
  top_strategies: [],
  lab: { enabled: false, agents: 0, searching: 0, evaluating: 0, graduated: 0, trials: 0, workers: 0, discovered_7d: 0 },
  tuning: [],
} as Fund;

describe('fundTiles', () => {
  test('the five fund tiles as the overview shows them, with their numbers and glossary keys', () => {
    const t = fundTiles(fund);
    assert.deepStrictEqual(
      t.map((x) => [x.label, x.value, x.glossary]),
      [
        ['Fund equity', '$103,200', 'equity'],
        ['Forward return', '+3.20%', 'forward_return'],
        ['Forward Sharpe', '1.23', 'sharpe'],
        ['Max drawdown', '8.00%', 'max_drawdown'],
        ['vs buy & hold', '−1.25 pp', 'vs_benchmark'],
      ]
    );
    assert.strictEqual(t[1].sub, 'to the close of 2026-12-15');
    assert.deepStrictEqual([t[0].num, t[0].unit, t[0].kind], [103200, 'USD', 'forward_paper']);
    assert.deepStrictEqual([t[3].num, t[3].unit], [0.08, 'fraction']);
  });
});

describe('floorTiles', () => {
  test('equity, return, Sharpe, drawdown, benchmark, strategies and traders', () => {
    const f = { ...fund, id: 'directional', name: 'Directional', capital: 50000, equity_now: 51000, strategies: 9, active_strategies: 4, traders: 3 } as unknown as FloorDetail;
    const t = floorTiles(f);
    assert.deepStrictEqual(
      t.map((x) => x.value),
      ['$51,000', '+3.20%', '1.23', '8.00%', '−1.25 pp', '4 / 9', '3']
    );
    assert.strictEqual(t[5].kind, 'count');
  });
});

describe('strategyTiles', () => {
  test('rank, forward results and days; unranked shows a dash', () => {
    const s = { floor: 'directional', rank: null, status: 'warming_up', forward_start: '2026-12-01', forward } as unknown as Strategy;
    const t = strategyTiles(s);
    assert.deepStrictEqual(
      t.map((x) => [x.label, x.value]),
      [
        ['Rank', '—'],
        ['Forward return', '+3.20%'],
        ['Sharpe', '1.23'],
        ['Max drawdown', '8.00%'],
        ['vs buy & hold', '−1.25 pp'],
        ['Forward days', 'warming up (14/14 days)'],
      ]
    );
    assert.strictEqual(t[0].num, null);
  });
});

describe('traderTiles', () => {
  test('capital, share, equity and forward results', () => {
    const tr = { capital: 20000, capital_share: 0.4, equity_now: 20500, forward } as unknown as Trader;
    assert.deepStrictEqual(
      traderTiles(tr).map((x) => x.value),
      ['$20,000', '40.0%', '$20,500', '+3.20%', '1.23', '8.00%']
    );
  });
});

const treasury: Treasury = {
  as_of: '2026-12-15T00:00:00Z',
  nav: 99000,
  liquid: 60000,
  reserve_required: 30000,
  reserve_months: 6,
  costs: [],
  costs_monthly: 5000,
  income_30d: 1200,
  costs_30d: 5000,
  net_cash_flow_30d: -3800,
  cost_ratio: 0.6061,
  breakeven_return_pct: 60.61,
  cash_flow: [],
  paper_note: 'Income is paper.',
};

describe('treasury stats', () => {
  test('cash flow tiles say which rest on paper and which are real', () => {
    const s = treasuryCashStats(treasury);
    assert.deepStrictEqual(
      s.map((x) => [x.label, x.value, x.basis]),
      [
        ['Trading income', '+$1,200', 'paper'],
        ['Costs', '$5,000', 'real'],
        ['Net cash flow', '−$3,800', 'paper'],
        ['Cost ratio', '60.61% of NAV a year', 'paper'],
        ['Break-even return', '+60.61% a year', 'paper'],
      ]
    );
    assert.strictEqual(s[1].kind, 'real');
    assert.strictEqual(s[0].kind, 'forward_paper');
  });

  test('solvency tiles', () => {
    assert.deepStrictEqual(
      treasurySolvencyStats(treasury).map((x) => [x.label, x.value, x.sub]),
      [
        ['NAV', '$99,000', 'fund equity after costs paid to date'],
        ['Liquid', '$60,000', 'cash plus positions exitable within a day'],
        ['Reserve required', '$30,000', '6 months of operating costs'],
      ]
    );
  });
});

describe('runwayTiles', () => {
  test('median, chance of closing and evidence, all estimates', () => {
    const f = {
      run_at: '2026-12-16T02:00:00Z',
      horizon_months: 36,
      median_months: 14.2,
      p10_months: 8,
      p90_months: null,
      p_close_12m: 0.18,
      evidence_days: 20,
      paths: 10000,
      seed: 7,
      prior: 'p',
      band: [],
      note: 'n',
    } as RunwayForecast;
    const t = runwayTiles(f);
    assert.deepStrictEqual(
      t.map((x) => [x.label, x.value, x.sub, x.kind]),
      [
        ['Median runway', '14.2 months', '8.0 months to beyond 36 months (80% band)', 'estimate'],
        ['Chance of closing within 12 months', '18%', 'share of 10,000 simulated paths', 'estimate'],
        ['Evidence', '20 days', 'forward paper days behind the forecast', 'count'],
      ]
    );
  });
});
