import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { RunwayForecast } from '../../contract/types.ts';
import { addMonths, bandSeries, historySeries, monthsText, pCloseText, runwaySummary } from '../src/services/runway-view.ts';

const forecast = (over: Partial<RunwayForecast> = {}): RunwayForecast => ({
  run_at: '2026-12-16T02:00:00Z',
  horizon_months: 24,
  median_months: 14.2,
  p10_months: 6.5,
  p90_months: null,
  p_close_12m: 0.234,
  evidence_days: 13,
  paths: 5000,
  seed: 1,
  prior: 'zero edge, Student-t',
  band: [
    { month: 0, p10: 30000, p50: 30000, p90: 30000 },
    { month: 1, p10: 27000, p50: 29500, p90: 32000 },
    { month: 2, p10: 24000, p50: 29000, p90: 34000 },
  ],
  note: 'Only 13 forward days.',
  ...over,
});

describe('addMonths', () => {
  test('calendar months from the run date, clamped to the month end', () => {
    assert.strictEqual(addMonths('2026-12-16T02:00:00Z', 0), '2026-12-16');
    assert.strictEqual(addMonths('2026-12-16T02:00:00Z', 1), '2027-01-16');
    assert.strictEqual(addMonths('2026-12-16', 14), '2028-02-16');
    assert.strictEqual(addMonths('2026-01-31', 1), '2026-02-28');
  });
});

describe('monthsText', () => {
  test('one decimal, and beyond the horizon when no value', () => {
    assert.strictEqual(monthsText(14.24, 24), '14.2 months');
    assert.strictEqual(monthsText(1, 24), '1.0 month');
    assert.strictEqual(monthsText(null, 24), 'beyond 24 months');
  });
});

describe('pCloseText', () => {
  test('a share as a whole percent, with a floor at under 1%', () => {
    assert.strictEqual(pCloseText(0.234), '23%');
    assert.strictEqual(pCloseText(0), '0%');
    assert.strictEqual(pCloseText(0.003), 'under 1%');
    assert.strictEqual(pCloseText(1), '100%');
  });
});

describe('runwaySummary', () => {
  test('median with its 80% band, the chance of closing and the evidence', () => {
    const s = runwaySummary(forecast());
    assert.strictEqual(s.median, '14.2 months');
    assert.strictEqual(s.band, '6.5 months to beyond 24 months (80% band)');
    assert.strictEqual(s.pClose, '23%');
    assert.strictEqual(s.evidence, '13 forward paper days, 5,000 simulated paths');
    assert.strictEqual(s.prior, 'zero edge, Student-t');
    assert.strictEqual(s.note, 'Only 13 forward days.');
    assert.strictEqual(s.runAt, '2026-12-16 02:00 UTC');
  });

  test('one evidence day is singular', () => {
    assert.strictEqual(runwaySummary(forecast({ evidence_days: 1, paths: 1 })).evidence, '1 forward paper day, 1 simulated path');
  });
});

describe('bandSeries', () => {
  test('the p10, p50 and p90 capital by calendar month', () => {
    const b = bandSeries(forecast());
    assert.deepStrictEqual(b.p50, [['2026-12-16', 30000], ['2027-01-16', 29500], ['2027-02-16', 29000]]);
    assert.deepStrictEqual(b.p10.map(([, v]) => v), [30000, 27000, 24000]);
    assert.deepStrictEqual(b.p90.map(([, v]) => v), [30000, 32000, 34000]);
  });

  test('sorted by month whatever the order given', () => {
    const f = forecast();
    f.band = f.band.slice().reverse();
    assert.deepStrictEqual(bandSeries(f).p50.map(([d]) => d), ['2026-12-16', '2027-01-16', '2027-02-16']);
  });
});

describe('historySeries', () => {
  test('oldest first, one point per day (the latest run of the day), the latest forecast included', () => {
    const h = historySeries(forecast(), [
      forecast({ run_at: '2026-12-15T02:00:00Z', median_months: 12, p_close_12m: 0.3, band: [] }),
      forecast({ run_at: '2026-12-14T09:00:00Z', median_months: null, p_close_12m: 0.1, band: [] }),
      forecast({ run_at: '2026-12-14T02:00:00Z', median_months: 9, p_close_12m: 0.5, band: [] }),
    ]);
    assert.deepStrictEqual(h.median, [['2026-12-14', 24], ['2026-12-15', 12], ['2026-12-16', 14.2]]);
    assert.deepStrictEqual(h.pClose, [['2026-12-14', 0.1], ['2026-12-15', 0.3], ['2026-12-16', 0.234]]);
    assert.strictEqual(h.capped, true);
  });

  test('nothing capped and no latest', () => {
    const h = historySeries(null, [forecast({ run_at: '2026-12-15T02:00:00Z' })]);
    assert.deepStrictEqual(h.median, [['2026-12-15', 14.2]]);
    assert.strictEqual(h.capped, false);
  });
});
