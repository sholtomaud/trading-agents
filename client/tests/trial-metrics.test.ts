import { test, describe } from 'node:test';
import assert from 'node:assert';
import {
  hasResults,
  startCapital,
  lastEquity,
  pnl,
  returnPct,
  benchmarkReturnPct,
  excessReturn,
  daysElapsed,
  lastMarkDate,
  maxDrawdown,
  positionLabel,
  engineLabel,
  portfolio,
} from '../src/services/trial-metrics.ts';
import { carry, hourly, trend, trials, waiting } from './fixtures/paper-trials.ts';

const close = (actual: number | null, expected: number, tolerance: number) =>
  assert.ok(
    actual !== null && Math.abs(actual - expected) < tolerance,
    `${actual} is not within ${tolerance} of ${expected}`
  );

// Ported from velez-agent Tests/VelezUITests/PaperTrialTests.swift.
describe('PaperTrial: reads equity, P&L, benchmark and open positions', () => {
  test('every fixture trial has results', () => {
    assert.ok(trials.every(hasResults));
  });

  test('hourly 5x', () => {
    assert.strictEqual(startCapital(hourly), 10_000);
    close(lastEquity(hourly), 10_245.72, 0.001);
    close(pnl(hourly), 245.72, 0.001);
    assert.strictEqual(daysElapsed(hourly), 5);
    assert.strictEqual(hourly.planned_days, 90);
    assert.strictEqual(lastMarkDate(hourly), '2026-12-07');
    assert.strictEqual(hourly.open_positions.length, 1);
    assert.strictEqual(hourly.open_positions[0].side, 'long');
    assert.strictEqual(hourly.benchmark?.name, 'BTC buy-and-hold');
    // 10,000 -> 9,890.62 is the deepest fall
    close(maxDrawdown(hourly), 0.010938, 0.0001);
  });

  test('carry', () => {
    assert.strictEqual(carry.trial_start, '2026-12-07');
    assert.strictEqual(carry.open_positions.length, 2);
    assert.notStrictEqual(carry.caveat, null);
  });

  test('trend', () => {
    assert.strictEqual(trend.open_positions.length, 0);
    assert.strictEqual(pnl(trend), 0);
  });

  test('carry legs have distinct ids and their coin', () => {
    const ids = new Set(carry.open_positions.map((p) => `${p.trial_id}|${p.index}`));
    assert.strictEqual(ids.size, 2);
    assert.deepStrictEqual(
      carry.open_positions.map((p) => p.symbol),
      ['BTC', 'ETH']
    );
  });
});

describe('PaperTrial: a frozen candidate with no complete day yet', () => {
  test('has no results and zero days elapsed', () => {
    const w = trials.map(waiting);
    assert.strictEqual(w.length, 3);
    assert.ok(w.every((t) => !hasResults(t) && daysElapsed(t) === 0));
  });

  test('falls back to the trial start capital, with zero P&L', () => {
    const w = waiting(hourly);
    assert.strictEqual(startCapital(w), 10_000);
    assert.strictEqual(lastEquity(w), 10_000);
    assert.strictEqual(pnl(w), 0);
    assert.strictEqual(returnPct(w), 0);
    assert.strictEqual(maxDrawdown(w), 0);
    assert.strictEqual(lastMarkDate(w), null);
    assert.strictEqual(benchmarkReturnPct(w), null);
  });

  test('one mark is not a result yet', () => {
    const one = { ...hourly, equity: hourly.equity.slice(0, 1) };
    assert.strictEqual(hasResults(one), false);
    assert.strictEqual(daysElapsed(one), 0);
  });
});

describe('returns', () => {
  test('return against start capital', () => {
    close(returnPct(hourly), 0.024572, 1e-9);
    close(returnPct(carry), -0.00193, 1e-9);
  });

  test('benchmark return from its first to its last point', () => {
    close(benchmarkReturnPct(hourly), 7922.53 / 9844.66 - 1, 1e-12);
    close(benchmarkReturnPct(carry), 0.021524, 1e-9);
    close(benchmarkReturnPct(trend), -0.195246, 1e-9);
  });

  test('a benchmark with one point, or a zero start, has no return', () => {
    const one = { ...hourly, benchmark: { name: 'BTC', equity: hourly.benchmark!.equity.slice(0, 1) } };
    assert.strictEqual(benchmarkReturnPct(one), null);
    const zero = {
      ...hourly,
      benchmark: { name: 'BTC', equity: [['a', 0], ['b', 1]] as [string, number][] },
    };
    assert.strictEqual(benchmarkReturnPct(zero), null);
  });

  test('excess return is the trial return minus the benchmark return', () => {
    close(excessReturn(trend), 0 - (8047.54 / 10000 - 1), 1e-12);
    assert.strictEqual(excessReturn(waiting(trend)), null);
  });
});

describe('maxDrawdown', () => {
  test('deepest peak-to-trough fall as a positive fraction', () => {
    const t = { ...hourly, equity: [100, 120, 90, 130, 117].map((v, i) => [`d${i}`, v] as [string, number]) };
    close(maxDrawdown(t), 0.25, 1e-12);
  });

  test('a rising or flat curve has none', () => {
    assert.strictEqual(maxDrawdown(trend), 0);
    const up = { ...hourly, equity: [1, 2, 3].map((v, i) => [`d${i}`, v] as [string, number]) };
    assert.strictEqual(maxDrawdown(up), 0);
  });

  test('carry falls 10,000 -> 9,980.70', () => {
    close(maxDrawdown(carry), 0.00193, 1e-9);
  });
});

describe('labels', () => {
  test('position label', () => {
    assert.strictEqual(positionLabel(trend), 'flat / cash');
    assert.strictEqual(positionLabel(hourly), 'long');
    assert.strictEqual(positionLabel(carry), '2 legs');
  });

  test('engine label', () => {
    assert.strictEqual(engineLabel('carry'), 'Carry · market-neutral');
    assert.strictEqual(engineLabel('velez_gate'), 'Velez agent');
    assert.strictEqual(engineLabel('trend'), 'Trend');
  });
});

describe('portfolio (KPI row)', () => {
  test('sums P&L and capital over trials with results', () => {
    const p = portfolio([carry, hourly, trend, waiting({ ...trend, id: 'x' })]);
    close(p.pnl, 226.42, 1e-9);
    assert.strictEqual(p.capital, 30_000);
    close(p.returnPct!, 226.42 / 30_000, 1e-12);
    assert.strictEqual(p.withResults, 3);
    assert.strictEqual(p.trials, 4);
    assert.strictEqual(p.waiting, 1);
    assert.strictEqual(p.openPositions, 3);
    assert.strictEqual(p.trialsInPosition, 2);
  });

  test('no results gives no P&L', () => {
    const p = portfolio(trials.map(waiting));
    assert.strictEqual(p.pnl, null);
    assert.strictEqual(p.returnPct, null);
    assert.strictEqual(p.waiting, 3);
  });
});
