import { test, describe } from 'node:test';
import assert from 'node:assert';
import { axisMoney, axisPercent } from '../src/services/chart-scale.ts';

describe('axis labels', () => {
  test('axisPercent: whole percent where it can, a decimal when the step needs it', () => {
    assert.strictEqual(axisPercent(0), '0%');
    assert.strictEqual(axisPercent(-0.05), '−5%');
    assert.strictEqual(axisPercent(0.1), '+10%');
    assert.strictEqual(axisPercent(-0.025), '−2.5%');
    assert.strictEqual(axisPercent(-0.0005), '−0.05%');
  });

  test('axisMoney: whole dollars with a true minus sign', () => {
    assert.strictEqual(axisMoney(9500), '$9,500');
    assert.strictEqual(axisMoney(10000), '$10,000');
    assert.strictEqual(axisMoney(-50), '−$50');
  });
});
