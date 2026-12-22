import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { Trial } from '../../contract/types.ts';
import {
  currentDrawdown,
  dailyReturns,
  drawdownSeries,
  exposure,
  feesPct,
  historicalVaR,
  riskOverview,
  worstDay,
} from '../src/services/risk.ts';
import { carry, hourly, trend, trials, waiting } from './fixtures/paper-trials.ts';

const close = (actual: number | null | undefined, expected: number, tolerance = 1e-9) =>
  assert.ok(
    actual !== null && actual !== undefined && Math.abs(actual - expected) < tolerance,
    `${actual} is not within ${tolerance} of ${expected}`
  );

const series = (...values: number[]): [string, number][] =>
  values.map((v, i) => [`2026-12-${String(i + 1).padStart(2, '0')}`, v]);

describe('drawdown', () => {
  test('drawdownSeries is each mark against the running peak, zero or below', () => {
    const dd = drawdownSeries(series(100, 110, 99, 121, 121));
    assert.deepStrictEqual(
      dd.map(([d]) => d),
      ['2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04', '2026-12-05']
    );
    close(dd[0][1], 0);
    close(dd[1][1], 0);
    close(dd[2][1], -0.1);
    close(dd[3][1], 0);
  });

  test('currentDrawdown is how far the last mark sits below the peak', () => {
    close(currentDrawdown({ equity: series(100, 120, 90) }), 0.25);
    close(currentDrawdown({ equity: series(100, 120, 130) }), 0);
    assert.strictEqual(currentDrawdown({ equity: [] }), 0);
  });
});

describe('daily returns, worst day and VaR', () => {
  test('dailyReturns are mark-to-mark changes', () => {
    const r = dailyReturns(series(100, 110, 99));
    assert.strictEqual(r.length, 2);
    close(r[0], 0.1);
    close(r[1], -0.1);
    assert.deepStrictEqual(dailyReturns(series(100)), []);
  });

  test('worstDay is the largest one-day fall, with its date', () => {
    const w = worstDay(series(100, 110, 99, 120))!;
    assert.strictEqual(w.date, '2026-12-03');
    close(w.ret, -0.1);
    assert.strictEqual(worstDay(series(100)), null);
  });

  test('historicalVaR needs the minimum number of daily returns', () => {
    assert.strictEqual(historicalVaR([-0.01, 0.02], { minDays: 20 }), null);
  });

  test('historicalVaR is the loss at the 5th percentile of the daily returns', () => {
    // 20 returns: -10%, -5%, then 18 of +1%. 5% of 20 is 1: the second-worst return.
    const rs = [-0.1, -0.05, ...Array(18).fill(0.01)];
    const v = historicalVaR(rs, { confidence: 0.95, minDays: 20 })!;
    close(v.loss, 0.05);
    assert.strictEqual(v.days, 20);
    assert.strictEqual(v.confidence, 0.95);
  });

  test('a VaR is never negative when every day gained', () => {
    const v = historicalVaR(Array(20).fill(0.01), { minDays: 20 })!;
    assert.strictEqual(v.loss, 0);
  });
});

describe('exposure and fees', () => {
  test('exposure is open notional against current equity', () => {
    const e = exposure(carry);
    close(e.notional, 10_000);
    close(e.equity, 9980.7);
    close(e.ratio!, 10_000 / 9980.7);
    assert.strictEqual(exposure(trend).notional, 0);
    close(exposure(trend).ratio!, 0);
  });

  test('feesPct is fees paid against start capital', () => {
    close(feesPct({ ...hourly, fees_paid: 126.74 }), 0.012674);
    close(feesPct({ ...hourly, fees_paid: 0, start_capital: 0, equity: [] }), 0);
  });
});

describe('riskOverview', () => {
  test('totals across trials and names the deepest drawdown', () => {
    const fees = (t: Trial, f: number): Trial => ({ ...t, fees_paid: f });
    const o = riskOverview([fees(hourly, 100), fees(carry, 38), fees(trend, 0)]);
    close(o.capital, 30_000);
    close(o.fees, 138);
    close(o.feesPct, 138 / 30_000);
    const notional = trials.reduce((s, t) => s + t.open_positions.reduce((a, p) => a + p.notional, 0), 0);
    close(o.notional, notional);
    close(o.ratio!, notional / o.equity);
    assert.ok(o.deepest);
    assert.deepStrictEqual(o.estimated, ['funding carry BTC+ETH']);
  });

  test('a waiting trial counts its capital but adds no drawdown', () => {
    const o = riskOverview([waiting(trend)]);
    assert.strictEqual(o.deepest, null);
    assert.strictEqual(o.withResults, 0);
    close(o.capital, trend.start_capital);
    close(o.equity, trend.start_capital);
  });
});
