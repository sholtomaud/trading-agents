import { test, describe } from 'node:test';
import assert from 'node:assert';
import { chartModel } from '../src/services/chart-model.ts';
import { axisMonths } from '../src/services/chart-scale.ts';

const fmt = (v: number) => String(v);

describe('chartModel: a shaded band between two series', () => {
  const series = [
    { key: 'p10', points: [['2026-12-01', 0], ['2026-12-03', 10]] as [string, number][] },
    { key: 'p90', points: [['2026-12-01', 20], ['2026-12-03', 40]] as [string, number][] },
  ];
  const input = { width: 120, height: 60, series, formatY: fmt, margin: { top: 0, right: 0, bottom: 0, left: 0 }, maxYTicks: 4 };

  test('no band unless asked', () => {
    assert.strictEqual(chartModel(input)!.band, null);
  });

  test('the upper series forward, the lower one back, closed', () => {
    const m = chartModel({ ...input, band: { lo: 'p10', hi: 'p90' } })!;
    // y runs 0..40 over 60 px: 40 → 0, 20 → 30, 10 → 45, 0 → 60.
    assert.strictEqual(m.band, 'M0,30L120,0L120,45L0,60Z');
  });

  test('a band naming a missing series draws nothing', () => {
    assert.strictEqual(chartModel({ ...input, band: { lo: 'p10', hi: 'nope' } })!.band, null);
  });
});

describe('axisMonths', () => {
  test('whole months without decimals', () => {
    assert.strictEqual(axisMonths(12), '12 mo');
    assert.strictEqual(axisMonths(0), '0 mo');
    assert.strictEqual(axisMonths(2.5), '2.5 mo');
  });
});
