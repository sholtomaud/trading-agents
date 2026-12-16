import { test, describe } from 'node:test';
import assert from 'node:assert';
import { sparkline } from '../src/services/sparkline.ts';

// Port of velez-agent TrialSparkline: both series on one axis, 5% padding top and bottom.
describe('sparkline', () => {
  test('needs at least two equity points', () => {
    assert.strictEqual(sparkline([], [], 100, 50), null);
    assert.strictEqual(sparkline([1], [1, 2], 100, 50), null);
  });

  test('scales equity across the width and the shared range down the height', () => {
    const s = sparkline([10, 20], [], 100, 100)!;
    // lo 10 -> bottom padding (y 95), hi 20 -> top padding (y 5)
    assert.strictEqual(s.equity, 'M0,95L100,5');
    assert.strictEqual(s.benchmark, null);
    assert.strictEqual(s.baseline, 95);
    assert.strictEqual(s.up, true);
  });

  test('benchmark shares the axis with equity', () => {
    const s = sparkline([10, 20, 15], [0, 10], 200, 100)!;
    // range 0..20: 10 -> 50, 20 -> 5, 15 -> 27.5, 0 -> 95
    assert.strictEqual(s.equity, 'M0,50L100,5L200,27.5');
    assert.strictEqual(s.benchmark, 'M0,95L200,50');
    assert.strictEqual(s.baseline, 50);
  });

  test('a flat line sits in the middle of a minimum span, not at an edge', () => {
    const s = sparkline([10000, 10000, 10000], [], 100, 40)!;
    // span = max(0, 10000 * 0.002) = 20; every point at lo -> y = 40 * 0.9 + 2 = 38
    assert.strictEqual(s.equity, 'M0,38L50,38L100,38');
    assert.strictEqual(s.up, true);
  });

  test('down when the last point is below the first', () => {
    assert.strictEqual(sparkline([10, 9], [], 10, 10)!.up, false);
  });

  test('a benchmark with one point is not drawn', () => {
    assert.strictEqual(sparkline([1, 2], [5], 10, 10)!.benchmark, null);
  });

  test('coordinates are rounded to two decimals', () => {
    const s = sparkline([0, 1, 2], [], 100, 30)!;
    assert.strictEqual(s.equity, 'M0,28.5L50,15L100,1.5');
    const t = sparkline([0, 1, 3], [], 10, 7)!;
    assert.match(t.equity, /^M0,6\.65L5,4\.55L10,0\.35$/);
  });
});
