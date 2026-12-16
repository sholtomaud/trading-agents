import { test, describe } from 'node:test';
import assert from 'node:assert';
import { chartModel } from '../src/services/chart-model.ts';

const margin = { top: 10, right: 10, bottom: 24, left: 56 };
const fmt = (v: number) => String(v);

describe('chartModel', () => {
  test('lays the series out in the plot area with nice y ticks and date x ticks', () => {
    const m = chartModel({
      width: 400,
      height: 200,
      margin,
      maxYTicks: 4,
      maxXTicks: 6,
      formatY: fmt,
      series: [
        {
          key: 'equity',
          points: [
            ['2026-12-01', 0],
            ['2026-12-11', 100],
          ],
        },
      ],
    })!;
    assert.deepStrictEqual(m.plot, { left: 56, top: 10, right: 390, bottom: 176 });
    assert.strictEqual(m.lines[0].d, 'M56,176L390,10');
    assert.deepStrictEqual(m.lines[0].end, { x: 390, y: 10 });
    assert.deepStrictEqual(
      m.yTicks.map((t) => [t.label, t.y]),
      [
        ['0', 176],
        ['50', 93],
        ['100', 10],
      ]
    );
    assert.deepStrictEqual(
      m.xTicks.map((t) => [t.label, Math.round(t.x * 10) / 10]),
      [
        ['Dec 1', 56],
        ['Dec 3', 122.8],
        ['Dec 5', 189.6],
        ['Dec 7', 256.4],
        ['Dec 9', 323.2],
        ['Dec 11', 390],
      ]
    );
    assert.strictEqual(m.lines[0].area, null);
  });

  test('every series shares one y axis and one date axis', () => {
    const m = chartModel({
      width: 400,
      height: 200,
      margin,
      maxYTicks: 4,
      formatY: fmt,
      series: [
        { key: 'a', points: [['2026-12-01', 50], ['2026-12-11', 100]] },
        { key: 'b', points: [['2026-12-06', 0], ['2026-12-11', 0]] },
      ],
    })!;
    assert.strictEqual(m.lines[0].d, 'M56,93L390,10');
    assert.strictEqual(m.lines[1].d, 'M223,176L390,176');
  });

  test('`include` widens the y domain and areas fill down to zero', () => {
    const m = chartModel({
      width: 400,
      height: 200,
      margin,
      maxYTicks: 4,
      formatY: fmt,
      include: [0],
      area: true,
      series: [{ key: 'dd', points: [['2026-12-01', 0], ['2026-12-11', -0.1]] }],
    })!;
    assert.deepStrictEqual(
      m.yTicks.map((t) => t.value),
      [-0.1, -0.05, 0]
    );
    assert.strictEqual(m.lines[0].d, 'M56,10L390,176');
    assert.strictEqual(m.lines[0].area, 'M56,10L56,10L390,176L390,10Z');
  });

  test('nothing to draw without two points in some series', () => {
    assert.strictEqual(
      chartModel({ width: 400, height: 200, formatY: fmt, series: [{ key: 'a', points: [['2026-12-01', 1]] }] }),
      null
    );
    assert.strictEqual(chartModel({ width: 400, height: 200, formatY: fmt, series: [] }), null);
  });

  test('a shorter series ends where its last date is', () => {
    const m = chartModel({
      width: 400,
      height: 200,
      margin,
      formatY: fmt,
      series: [
        { key: 'a', points: [['2026-12-01', 1], ['2026-12-11', 2]] },
        { key: 'b', points: [['2026-12-01', 1]] },
      ],
    })!;
    assert.strictEqual(m.lines[1].d, 'M56,' + m.lines[1].end!.y);
  });
});
