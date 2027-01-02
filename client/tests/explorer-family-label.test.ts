import { test } from 'node:test';
import assert from 'node:assert/strict';
import { familyLabel } from '../src/services/trainees-view.ts';

test('the explorer family says what its agents do', () => {
  assert.equal(familyLabel('explorer'), 'explorer (finds its own style)');
});
