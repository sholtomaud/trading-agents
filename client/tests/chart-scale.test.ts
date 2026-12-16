import { test, describe } from 'node:test';
import assert from 'node:assert';
import {
  areaPath,
  dateScale,
  dateTicks,
  dayNumber,
  linePath,
  linearScale,
  niceTicks,
  shortDate,
} from '../src/services/chart-scale.ts';

describe('linearScale', () => {
  test('maps the domain onto the range, either way round', () => {
    const y = linearScale([0, 100], [200, 0]);
    assert.strictEqual(y(0), 200);
    assert.strictEqual(y(100), 0);
    assert.strictEqual(y(25), 150);
    assert.strictEqual(y(150), -100);
  });

  test('an empty domain maps to the middle of the range', () => {
    const x = linearScale([5, 5], [0, 300]);
    assert.strictEqual(x(5), 150);
    assert.strictEqual(x(99), 150);
  });
});

describe('niceTicks', () => {
  test('rounds the domain out to steps of 1, 2 or 5 times a power of ten', () => {
    const t = niceTicks(8957.68, 10245.72, 5);
    assert.deepStrictEqual(t.ticks, [8500, 9000, 9500, 10000, 10500]);
    assert.strictEqual(t.lo, 8500);
    assert.strictEqual(t.hi, 10500);
    assert.strictEqual(t.step, 500);
  });

  test('takes the smallest step that keeps to the tick budget', () => {
    assert.deepStrictEqual(niceTicks(0, 1, 5).ticks, [0, 0.2, 0.4, 0.6, 0.8, 1]);
    assert.deepStrictEqual(niceTicks(0, 1, 10).ticks.length, 11);
    assert.deepStrictEqual(niceTicks(0, 1, 2).ticks, [0, 0.5, 1]);
  });

  test('has no floating-point noise in the ticks', () => {
    const t = niceTicks(-0.1257, 0, 4);
    assert.deepStrictEqual(t.ticks, [-0.15, -0.1, -0.05, 0]);
  });

  test('a flat series still gets a span around its value', () => {
    const t = niceTicks(10000, 10000, 4);
    assert.ok(t.lo < 10000 && t.hi > 10000, JSON.stringify(t));
    assert.ok(t.ticks.includes(10000));
    assert.deepStrictEqual(niceTicks(0, 0, 4).ticks.includes(0), true);
  });
});

describe('dates', () => {
  test('dayNumber counts UTC days', () => {
    assert.strictEqual(dayNumber('1970-01-02'), 1);
    assert.strictEqual(dayNumber('2026-12-03') - dayNumber('2026-11-30'), 3);
  });

  test('dateScale spaces points by calendar day, not by index', () => {
    const x = dateScale('2026-12-01', '2026-12-11', [0, 100]);
    assert.strictEqual(x('2026-12-01'), 0);
    assert.strictEqual(x('2026-12-06'), 50);
    assert.strictEqual(x('2026-12-11'), 100);
  });

  test('dateTicks steps through 1, 2, 7, 14 and 28 days to keep to the budget', () => {
    assert.deepStrictEqual(dateTicks('2026-12-02', '2026-12-04', 6), ['2026-12-02', '2026-12-03', '2026-12-04']);
    assert.deepStrictEqual(dateTicks('2026-12-02', '2026-12-15', 7), [
      '2026-12-02',
      '2026-12-04',
      '2026-12-06',
      '2026-12-08',
      '2026-12-10',
      '2026-12-12',
      '2026-12-14',
    ]);
    assert.deepStrictEqual(dateTicks('2026-12-02', '2026-12-15', 3), ['2026-12-02', '2026-12-09']);
    assert.strictEqual(dateTicks('2026-12-01', '2027-03-01', 6).length <= 6, true);
    assert.deepStrictEqual(dateTicks('2026-12-02', '2026-12-02', 6), ['2026-12-02']);
  });

  test('shortDate labels a tick', () => {
    assert.strictEqual(shortDate('2026-12-02'), 'Dec 2');
    assert.strictEqual(shortDate('2027-01-15'), 'Jan 15');
  });
});

describe('paths', () => {
  test('linePath joins points, rounded to hundredths', () => {
    assert.strictEqual(linePath([]), '');
    assert.strictEqual(
      linePath([
        [0, 1.234],
        [10.005, 2],
      ]),
      'M0,1.23L10.01,2'
    );
  });

  test('areaPath closes the line down to a baseline', () => {
    assert.strictEqual(
      areaPath(
        [
          [0, 5],
          [10, 8],
        ],
        0
      ),
      'M0,0L0,5L10,8L10,0Z'
    );
    assert.strictEqual(areaPath([], 0), '');
  });
});
