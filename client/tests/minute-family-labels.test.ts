import { test } from 'node:test';
import assert from 'node:assert/strict';
import { familyLabel } from '../src/services/trainees-view.ts';

test('the minute-bar families have readable names', () => {
  assert.equal(familyLabel('minute_reversal'), 'minute reversal');
  assert.equal(familyLabel('minute_breakout'), 'minute breakout');
  assert.equal(familyLabel('lead_lag'), 'lead-lag (minutes)');
});
