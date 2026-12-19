import { test } from 'node:test';
import assert from 'node:assert';
import { axisShare } from '../src/services/chart-scale.ts';

test('axisShare: a 0..1 share as an unsigned percent', () => {
  assert.strictEqual(axisShare(0), '0%');
  assert.strictEqual(axisShare(0.25), '25%');
  assert.strictEqual(axisShare(0.125), '12.5%');
  assert.strictEqual(axisShare(1), '100%');
});
