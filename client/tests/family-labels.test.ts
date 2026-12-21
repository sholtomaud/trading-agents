import { test } from 'node:test';
import assert from 'node:assert';
import { familyLabel } from '../src/services/trainees-view.ts';

test('the neuroevolution family has a readable label', () => {
  assert.strictEqual(familyLabel('neuro'), 'neuroevolution (NEAT)');
  assert.strictEqual(familyLabel('breakout'), 'breakout');
  assert.strictEqual(familyLabel('unknown_family'), 'unknown_family');
});
