import { test, describe } from 'node:test';
import assert from 'node:assert';
import { simChartModel, spread, valueOn } from '../src/services/sim-chart-model.ts';

const line = { key: 'a', label: 'A', points: [[0, 100], [5, 200], [10, 150]] as [number, number][] };

describe('simulation chart', () => {
  test('days run left to right over the whole run, money bottom to top', () => {
    const m = simChartModel([line], 20, 600, 200, 10)!;
    assert.strictEqual(m.x(0), m.plot.left);
    assert.strictEqual(m.x(20), m.plot.right);
    assert.ok(m.y(200) < m.y(100));
    assert.strictEqual(m.lines[0].end[0], m.x(10));
    assert.strictEqual(m.xTicks[0].label, 'Start');
  });

  test('the axis reaches the closing level, and nothing to draw is no chart', () => {
    const m = simChartModel([line], 20, 600, 200, 10, [0])!;
    assert.ok(m.y(0) <= m.plot.bottom);
    assert.strictEqual(simChartModel([], 20, 600, 200, 10), null);
  });

  test('labels move apart and stay inside the plot', () => {
    assert.deepStrictEqual(spread([50, 52, 100], 14, 10, 200), [50, 64, 100]);
    assert.deepStrictEqual(spread([198, 199], 14, 10, 200), [186, 200]);
  });

  test('a day between two points shows the last known value, not one in between', () => {
    assert.deepStrictEqual([valueOn(line, 4), valueOn(line, 5), valueOn(line, 99)], [100, 200, 150]);
  });
});
