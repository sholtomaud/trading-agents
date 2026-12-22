import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { LabAgentDetail, LabAgentPage, LabAgentSummary, LabGateVerdict, LabRooms } from '../../contract/types.ts';
import {
  agentsQuery,
  behaviourBars,
  gateView,
  pageInfo,
  roomCards,
  sharpe,
  stateChips,
  traineeRows,
  trainingCurve,
} from '../src/services/trainees-view.ts';

const summary = (over: Partial<LabAgentSummary> = {}): LabAgentSummary => ({
  id: 'r1-0001',
  room_id: 'room-1',
  family: 'velez_gate',
  state: 'searching',
  generation: 8,
  trials: 40,
  best_train: 2.345,
  best_validation: -0.5,
  test: null,
  tests: 0,
  strikes: 0,
  stagnant: 2,
  note: null,
  last_activity: '2026-12-16T09:10:00Z',
  ...over,
});

const verdict = (passed: boolean): LabGateVerdict => ({
  id: 1,
  trial_id: 12,
  passed,
  reasons: [
    { rule: 'sharpe', passed, value: passed ? 1.4 : -4.4, threshold: 1, text: passed ? 'Test Sharpe 1.40 ≥ 1.00' : 'Test Sharpe −4.40 < 1.00' },
    { rule: 'trades', passed: true, value: 79, threshold: 30, text: '79 test trades ≥ 30' },
    { rule: 'buy_and_hold', passed: true, value: -0.26, threshold: -0.29, text: 'Return −26.07% beats buy-and-hold −28.82%' },
  ],
  metrics: { sharpe: -4.4, total_return: -0.26, max_dd: 0.3, trades: 79, win_rate: 0.4, fees: 120, buy_and_hold_return: -0.29, days: 61 },
  deflated_sharpe: 0.0123,
  n_trials: 1200,
  window: { kind: 'test', start: '2026-10-01', end: '2026-12-01' },
  created_at: '2026-12-16T09:20:00Z',
});

describe('sharpe', () => {
  test('two decimals with a real minus; a dash for none', () => {
    assert.strictEqual(sharpe(2.345), '2.35');
    assert.strictEqual(sharpe(-0.5), '−0.50');
    assert.strictEqual(sharpe(null), '—');
    assert.strictEqual(sharpe(-0.001), '0.00');
  });
});

describe('agentsQuery', () => {
  test('only the filters that are set, with the page offset', () => {
    assert.strictEqual(agentsQuery({ room: '', state: 'searching', family: '', sort: 'validation', offset: 50, limit: 50 }),
      'state=searching&sort=validation&limit=50&offset=50');
    assert.strictEqual(agentsQuery({ room: 'room-2', state: '', family: 'trend', sort: 'trials', offset: 0, limit: 50 }),
      'room=room-2&family=trend&sort=trials&limit=50&offset=0');
  });
});

describe('pageInfo', () => {
  test('range label and the neighbouring pages', () => {
    assert.deepStrictEqual(pageInfo(120, 50, 50), { label: '51–100 of 120', prev: 0, next: 100 });
    assert.deepStrictEqual(pageInfo(120, 100, 50), { label: '101–120 of 120', prev: 50, next: null });
    assert.deepStrictEqual(pageInfo(0, 0, 50), { label: 'No trainees', prev: null, next: null });
  });
});

describe('stateChips', () => {
  test('every state in lifecycle order, with counts', () => {
    const c = stateChips({ idle: 3, searching: 50, evaluating: 1, graduated: 0, struck: 0, retired: 4 });
    assert.deepStrictEqual(c.map((x) => [x.state, x.label, x.count]), [
      ['idle', 'Idle', 3], ['searching', 'Searching', 50], ['evaluating', 'On test window', 1],
      ['graduated', 'Graduated', 0], ['struck', 'Struck', 0], ['retired', 'Retired', 4],
    ]);
  });
});

describe('traineeRows', () => {
  test('backtest scores, state and the latest gate verdict', () => {
    const page: LabAgentPage = {
      total: 2, offset: 0, limit: 50,
      counts: { idle: 0, searching: 2, evaluating: 0, graduated: 0, struck: 0, retired: 0 },
      agents: [
        summary(),
        summary({ id: 'r1-0002', state: 'idle', test: { passed: false, sharpe: -4.4, trades: 79, total_return: -0.26, buy_and_hold_return: -0.29, deflated_sharpe: 0 }, tests: 1, note: 'missing data: perp 1h bars for BTCUSDT' }),
      ],
    };
    const rows = traineeRows(page, Date.parse('2026-12-16T09:30:00Z'));
    assert.strictEqual(rows[0].href, '/trainees/r1-0001');
    assert.strictEqual(rows[0].family, 'velez_gate genome');
    assert.strictEqual(rows[0].room, 'Room 1');
    assert.strictEqual(rows[0].stateLabel, 'Searching');
    assert.strictEqual(rows[0].train, '2.35');
    assert.strictEqual(rows[0].validation, '−0.50');
    assert.strictEqual(rows[0].validationTone, 'down');
    assert.strictEqual(rows[0].test, 'not tested');
    assert.strictEqual(rows[0].activity, '20 min ago');
    assert.strictEqual(rows[1].test, 'failed · Sharpe −4.40');
    assert.strictEqual(rows[1].testTone, 'down');
    assert.strictEqual(rows[1].note, 'missing data: perp 1h bars for BTCUSDT');
  });
});

describe('roomCards', () => {
  test('floor, agents, trials, graduations, share and archive coverage', () => {
    const lab: LabRooms = {
      enabled: true, running: false, families: ['velez_gate'], generation_seconds: 60, agents_per_room: 30,
      windows: { train: { start: '2026-04-01', end: '2026-08-01' }, validation: { start: '2026-08-01', end: '2026-10-01' }, test: { start: '2026-10-01', end: '2026-12-01' } },
      gate: { min_sharpe: 1, min_trades: 30, min_validation_sharpe: 1, min_validation_trades: 10 },
      rooms: [{
        id: 'room-1', name: 'Room 1', floor: 'market_neutral', families: ['carry'], universe: ['BTCUSDT', 'ETHUSDT'],
        agents: 30, states: { idle: 10, searching: 19, evaluating: 1, graduated: 0, struck: 0, retired: 3 },
        trials: 12345, tests: 7, graduations: 0, jobs: { queued: 19, running: 2, done: 300, failed: 1 },
        share: 1, compute_share: 0.5, archive: { filled: 37, cells: 256, bins: 4 },
      }],
    };
    const [c] = roomCards(lab);
    assert.strictEqual(c.title, 'Room 1');
    assert.strictEqual(c.floor, 'Market-neutral floor');
    assert.strictEqual(c.families, 'funding carry');
    assert.strictEqual(c.universe, 'BTCUSDT, ETHUSDT');
    assert.deepStrictEqual(c.stats.map((s) => [s.label, s.value]), [
      ['Learning', '30'], ['Trials', '12,345'], ['Tested', '7'], ['Graduated', '0'],
      ['Compute share', '50%'], ['Archive', '37 / 256'],
    ]);
    assert.strictEqual(c.jobs, '19 queued · 2 running · 300 done · 1 failed');
    assert.strictEqual(c.retired, '3 retired');
  });
});

describe('trainingCurve', () => {
  const curve: LabAgentDetail['curve'] = [1, 2, 3, 4].map((g) => ({
    generation: g, best_train: g * 0.5, median_train: g * 0.25, validation: g === 2 ? null : -g * 0.1,
    best_validation: -0.1, evaluated: 5, novel: 1, created_at: '2026-12-16T09:00:00Z',
  }));

  test('train best, train median and validation by generation, on one Sharpe axis', () => {
    const m = trainingCurve(curve, 600, 240)!;
    assert.deepStrictEqual(m.lines.map((l) => l.key), ['median', 'train', 'validation']);
    assert.ok(m.lines.every((l) => l.d.startsWith('M')));
    // A generation without a validation score breaks the line rather than inventing a point.
    assert.strictEqual((m.lines[2].d.match(/M/g) ?? []).length, 2);
    assert.ok(m.yTicks.some((t) => t.label === '0'));
    assert.deepStrictEqual(m.xTicks.map((t) => t.label), ['1', '2', '3', '4']);
    assert.strictEqual(m.plot.left, 44);
  });

  test('nothing to draw before the second generation', () => {
    assert.strictEqual(trainingCurve(curve.slice(0, 1), 600, 240), null);
  });
});

describe('gateView', () => {
  test('a failed verdict with every rule and the deflated Sharpe', () => {
    const g = gateView(verdict(false));
    assert.strictEqual(g.title, 'Failed the gate');
    assert.strictEqual(g.tone, 'down');
    assert.deepStrictEqual(g.reasons.map((r) => r.mark), ['✗', '✓', '✓']);
    assert.strictEqual(g.window, 'Test window 2026-10-01 to 2026-11-30');
    assert.strictEqual(g.deflated, 'Deflated Sharpe 0.01 with N = 1,200 trials in the room');
  });

  test('a pass', () => {
    const g = gateView(verdict(true));
    assert.strictEqual(g.title, 'Passed the gate');
    assert.strictEqual(g.tone, 'up');
  });
});

describe('behaviourBars', () => {
  test('the four descriptors as labelled fractions', () => {
    const b = behaviourBars([0.25, 0.5, 0.75, 1]);
    assert.deepStrictEqual(b.map((x) => [x.label, x.percent]), [
      ['Holding time', 25], ['Turnover', 50], ['Net exposure', 75], ['Long share', 100],
    ]);
    assert.strictEqual(b[2].hint, 'short ← 0.5 neutral → long');
  });
});
