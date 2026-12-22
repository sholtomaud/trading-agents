import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { FloorCurve, FloorSummary, ForwardStats, GateSetting, LabPulse, StrategySummary } from '../../contract/types.ts';
import {
  MIN_DAYS_DEFAULT,
  curveSeries,
  ddText,
  discoveredBy,
  filterStrategies,
  floorLabel,
  forwardDaysText,
  gateRows,
  holdingsText,
  labPulseItems,
  leaderboardRow,
  loadMessage,
  normalise,
  pctPoints,
  ppText,
  rankFloors,
  shareText,
  sortStrategies,
  styleLabel,
} from '../src/services/pool-view.ts';

const fwd = (over: Partial<ForwardStats> = {}): ForwardStats => ({
  days: 20,
  return_pct: 3.2,
  sharpe: 1.5,
  max_drawdown: 0.08,
  vs_benchmark_pct: 1.25,
  trades: 12,
  ...over,
});

const strat = (id: string, over: Partial<StrategySummary> = {}): StrategySummary => ({
  id,
  name: id,
  floor: 'directional',
  family: 'trend',
  source: 'lab',
  discovered_by: 'room-1-a3',
  symbols: ['BTCUSDT'],
  params_summary: 'fast 10, slow 50',
  frozen_on: '2026-11-01',
  forward_start: '2026-11-02',
  status: 'active',
  rank: 1,
  forward: fwd(),
  backtest: {
    window_start: '2026-01-01',
    window_end: '2026-06-30',
    sharpe: 2.1,
    return_pct: 18.4,
    trades: 40,
    deflated_sharpe: 0.62,
    n_trials: 512,
  },
  traders: 2,
  spark: [1, 1.01, 1.03],
  ...over,
});

describe('number formats', () => {
  test('percent values (not fractions) with a real minus', () => {
    assert.strictEqual(pctPoints(3.2), '+3.20%');
    assert.strictEqual(pctPoints(-1.049), '−1.05%');
    assert.strictEqual(pctPoints(0), '+0.00%');
    assert.strictEqual(pctPoints(-0.001), '+0.00%');
    assert.strictEqual(pctPoints(null), '—');
  });

  test('percentage points against buy-and-hold', () => {
    assert.strictEqual(ppText(1.25), '+1.25 pp');
    assert.strictEqual(ppText(-0.5), '−0.50 pp');
    assert.strictEqual(ppText(null), '—');
  });

  test('a drawdown fraction as a magnitude', () => {
    assert.strictEqual(ddText(0.08), '8.00%');
    assert.strictEqual(ddText(null), '—');
  });

  test('a capital share', () => {
    assert.strictEqual(shareText(0.4), '40.0%');
    assert.strictEqual(shareText(1 / 3), '33.3%');
  });
});

describe('labels', () => {
  test('floors and trader styles', () => {
    assert.strictEqual(floorLabel('directional'), 'Directional');
    assert.strictEqual(floorLabel('market_neutral'), 'Market-neutral');
    assert.strictEqual(styleLabel('top3'), 'Top 3');
    assert.strictEqual(styleLabel('inverse_vol'), 'Inverse volatility');
  });

  test('holdings', () => {
    assert.strictEqual(
      holdingsText([
        { strategy_id: 'a', strategy_name: 'hourly 5x', weight: 0.6 },
        { strategy_id: 'b', strategy_name: 'trend 1d', weight: 0.4 },
      ]),
      'hourly 5x 60.0% · trend 1d 40.0%'
    );
    assert.strictEqual(holdingsText([]), 'Cash: no strategy held');
  });
});

describe('forwardDaysText', () => {
  test('warming up shows progress to the minimum', () => {
    assert.strictEqual(forwardDaysText(strat('a', { status: 'warming_up', rank: null, forward: fwd({ days: 5 }) }), 14), 'warming up (5/14 days)');
  });

  test('otherwise the day count', () => {
    assert.strictEqual(forwardDaysText(strat('a'), 14), '20 days');
    assert.strictEqual(forwardDaysText(strat('a', { forward: fwd({ days: 1 }) }), 14), '1 day');
  });

  test('the default minimum is 14 days', () => {
    assert.strictEqual(MIN_DAYS_DEFAULT, 14);
  });
});

describe('discoveredBy', () => {
  test('a lab strategy links to its trainee', () => {
    assert.deepStrictEqual(discoveredBy(strat('a')), { text: 'room-1-a3', href: '/trainees/room-1-a3' });
  });

  test('a seed links to its trial when it has one', () => {
    const seed = strat('hourly_5x', { source: 'seed', discovered_by: 'velez-agent' });
    assert.deepStrictEqual(discoveredBy(seed, 'hourly_5x'), { text: 'velez-agent (seed)', href: '/trials/hourly_5x' });
    assert.deepStrictEqual(discoveredBy(seed), { text: 'velez-agent (seed)', href: null });
  });

  test('unknown discoverer', () => {
    assert.deepStrictEqual(discoveredBy(strat('a', { discovered_by: null })), { text: '—', href: null });
  });
});

describe('sortStrategies', () => {
  const rows = [
    strat('retired', { status: 'retired', rank: null, forward: fwd({ sharpe: 3 }) }),
    strat('warm-5', { status: 'warming_up', rank: null, forward: fwd({ days: 5, sharpe: null }) }),
    strat('b', { rank: 2, forward: fwd({ sharpe: 0.9, return_pct: 9 }) }),
    strat('probation', { status: 'probation', rank: null }),
    strat('a', { rank: 1, forward: fwd({ sharpe: 1.8, return_pct: 2, max_drawdown: 0.02 }) }),
    strat('warm-9', { status: 'warming_up', rank: null, forward: fwd({ days: 9, sharpe: null }) }),
  ];

  test('ranked by forward Sharpe, then warming up by days, then probation, then retired', () => {
    assert.deepStrictEqual(
      sortStrategies(rows).map((s) => s.id),
      ['a', 'b', 'warm-9', 'warm-5', 'probation', 'retired']
    );
  });

  test('backtest numbers never change the order', () => {
    const flipped = rows.map((s) => ({ ...s, backtest: { ...s.backtest, sharpe: s.id === 'b' ? 99 : -1 } }));
    assert.deepStrictEqual(
      sortStrategies(flipped).map((s) => s.id),
      sortStrategies(rows).map((s) => s.id)
    );
  });

  test('by forward return keeps the unranked after the ranked', () => {
    assert.deepStrictEqual(
      sortStrategies(rows, 'return').map((s) => s.id).slice(0, 2),
      ['b', 'a']
    );
  });

  test('by drawdown: smallest first among the ranked', () => {
    assert.deepStrictEqual(sortStrategies(rows, 'drawdown')[0].id, 'a');
  });

  test('does not change its input', () => {
    const before = rows.map((s) => s.id);
    sortStrategies(rows);
    assert.deepStrictEqual(rows.map((s) => s.id), before);
  });
});

describe('filterStrategies', () => {
  const rows = [
    strat('a'),
    strat('b', { floor: 'market_neutral' }),
    strat('c', { status: 'warming_up', rank: null }),
  ];

  test('by floor, by status, or both; empty is everything', () => {
    assert.deepStrictEqual(filterStrategies(rows, {}).map((s) => s.id), ['a', 'b', 'c']);
    assert.deepStrictEqual(filterStrategies(rows, { floor: 'market_neutral' }).map((s) => s.id), ['b']);
    assert.deepStrictEqual(filterStrategies(rows, { status: 'warming_up' }).map((s) => s.id), ['c']);
    assert.deepStrictEqual(filterStrategies(rows, { floor: 'directional', status: 'active' }).map((s) => s.id), ['a']);
  });
});

describe('leaderboardRow', () => {
  test('a ranked lab strategy, forward and backtest kept apart', () => {
    const r = leaderboardRow(strat('lab-7', { name: 'trend · room-1-a3' }), 14);
    assert.deepStrictEqual(r, {
      id: 'lab-7',
      href: '/strategies/lab-7',
      rank: '1',
      name: 'trend · room-1-a3',
      floor: 'Directional',
      family: 'trend + vol target',
      source: 'Lab',
      discoveredBy: { text: 'room-1-a3', href: '/trainees/room-1-a3' },
      days: '20 days',
      ret: '+3.20%',
      retTone: 'up',
      sharpe: '1.50',
      maxDd: '8.00%',
      vsBh: '+1.25 pp',
      vsBhTone: 'up',
      btSharpe: '2.10',
      btDeflated: '0.62',
      traders: '2',
      status: 'Active',
      statusKey: 'active',
      spark: [1, 1.01, 1.03],
    });
  });

  test('a warming-up strategy has no rank and says how far it is', () => {
    const r = leaderboardRow(strat('w', { status: 'warming_up', rank: null, forward: fwd({ days: 3, sharpe: null }) }), 14);
    assert.strictEqual(r.rank, '—');
    assert.strictEqual(r.days, 'warming up (3/14 days)');
    assert.strictEqual(r.sharpe, '—');
  });
});

describe('rankFloors', () => {
  const floor = (id: FloorSummary['id'], rank: number | null): FloorSummary => ({
    id,
    name: id,
    description: '',
    rank,
    capital: 1,
    equity_now: 1,
    forward: fwd(),
    strategies: 1,
    active_strategies: 1,
    traders: 1,
    best_strategy: null,
    spark: [],
  });

  test('best rank first, unranked last', () => {
    assert.deepStrictEqual(
      rankFloors([floor('directional', null), floor('market_neutral', 1)]).map((f) => f.id),
      ['market_neutral', 'directional']
    );
    assert.deepStrictEqual(
      rankFloors([floor('market_neutral', 2), floor('directional', 1)]).map((f) => f.id),
      ['directional', 'market_neutral']
    );
  });
});

describe('curves', () => {
  test('normalise to the change since the first point', () => {
    assert.deepStrictEqual(
      normalise([
        ['2026-12-01', 10000],
        ['2026-12-02', 10250],
        ['2026-12-03', 9900],
      ]),
      [
        ['2026-12-01', 0],
        ['2026-12-02', 0.025],
        ['2026-12-03', -0.01],
      ]
    );
    assert.deepStrictEqual(normalise([]), []);
    assert.deepStrictEqual(normalise([['2026-12-01', 0]]), []);
  });

  test('one series per floor, each its own colour', () => {
    const curves: FloorCurve[] = [
      { floor: 'directional', name: 'Directional', equity: [['2026-12-01', 1], ['2026-12-02', 1.02]] },
      { floor: 'market_neutral', name: 'Market-neutral', equity: [['2026-12-01', 1], ['2026-12-02', 0.99]] },
    ];
    const s = curveSeries(curves);
    assert.deepStrictEqual(
      s.map((x) => [x.key, x.label, x.tone]),
      [
        ['floor-directional', 'Directional', 'accent'],
        ['floor-market_neutral', 'Market-neutral', 'warn'],
      ]
    );
    assert.ok(Math.abs(s[0].points[1][1] - 0.02) < 1e-12);
    assert.ok(Math.abs(s[1].points[1][1] + 0.01) < 1e-12);
  });
});

describe('gateRows', () => {
  const setting = (over: Partial<GateSetting>): GateSetting => ({
    name: 'gate_min_sharpe',
    label: 'Test-window Sharpe to graduate',
    value: 1.1,
    lo: 0.8,
    hi: 1.5,
    set_by: 'floor_supervisor',
    changed_at: '2026-12-15T00:00:00Z',
    reason: 'Graduates trailed buy-and-hold forward',
    ...over,
  });

  test('value, bounds, who set it and why', () => {
    assert.deepStrictEqual(gateRows([setting({})]), [
      {
        name: 'gate_min_sharpe',
        label: 'Test-window Sharpe to graduate',
        value: '1.10',
        bounds: '0.80 to 1.50',
        setBy: 'Floor supervisor (bot)',
        when: '2026-12-15',
        reason: 'Graduates trailed buy-and-hold forward',
        fixed: false,
      },
    ]);
  });

  test('the trade count is a whole number and never moves; an untouched setting says so', () => {
    const [r] = gateRows([
      setting({ name: 'gate_min_trades', label: 'Test-window trades', value: 20, lo: 20, hi: 20, set_by: 'config', changed_at: null, reason: null }),
    ]);
    assert.strictEqual(r.value, '20');
    assert.strictEqual(r.bounds, 'fixed');
    assert.strictEqual(r.setBy, 'Config (.ini)');
    assert.strictEqual(r.when, '—');
    assert.strictEqual(r.reason, 'Not changed since start');
    assert.strictEqual(r.fixed, true);
  });

  test('a room manager setting', () => {
    assert.strictEqual(gateRows([setting({ name: 'min_validation_sharpe', set_by: 'room_manager' })])[0].setBy, 'Room manager (bot)');
  });
});

describe('labPulseItems', () => {
  const lab: LabPulse = {
    enabled: true,
    agents: 24,
    searching: 18,
    evaluating: 3,
    graduated: 2,
    trials: 12345,
    workers: 4,
    discovered_7d: 1,
  };

  test('counts with one-line meanings', () => {
    assert.deepStrictEqual(labPulseItems(lab), [
      { label: 'Training', value: '18', sub: 'agents searching for a strategy' },
      { label: 'Evaluating', value: '3', sub: 'candidates waiting on the test window' },
      { label: 'Graduated', value: '2', sub: 'passed the gate, now in a pool' },
      { label: 'Trials run', value: '12,345', sub: 'backtests in the lab ledger' },
      { label: 'Workers', value: '4', sub: 'processes running backtests now' },
      { label: 'New in 7 days', value: '1', sub: 'strategies added to the pools' },
    ]);
  });

  test('a lab that is off says so', () => {
    assert.deepStrictEqual(labPulseItems({ ...lab, enabled: false }), []);
  });
});

describe('loadMessage', () => {
  test('starting, missing and offline each explain themselves', () => {
    assert.deepStrictEqual(loadMessage('starting', 'strategy'), {
      title: 'The strategy pool is starting',
      text: 'The server is still building the pool from the archive. This page fills in by itself when it is ready.',
    });
    assert.deepStrictEqual(loadMessage('missing', 'strategy', 'zzz'), {
      title: 'Strategy not found',
      text: 'There is no strategy called “zzz”.',
    });
    assert.deepStrictEqual(loadMessage('offline', 'trader'), {
      title: 'Server unreachable',
      text: 'Could not reach the agent server. Retrying…',
    });
  });
});
