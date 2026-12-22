import { test } from 'node:test';
import assert from 'node:assert';
import { asOfText } from '../src/services/floor-risk-view.ts';

test('the floor risk panel says when its positions are from', () => {
  assert.strictEqual(asOfText({ as_of: '2026-12-21', decided_at: null }), 'Paper positions at the close of 2026-12-21');
  assert.strictEqual(asOfText({ as_of: '2026-12-21' }), 'Paper positions at the close of 2026-12-21');
  assert.strictEqual(asOfText({ as_of: null, decided_at: null }), '');
  assert.strictEqual(
    asOfText({ as_of: '2026-12-21', decided_at: '2026-12-22T11:00:00Z' }),
    "Paper positions after each strategy's last decision, the latest at Dec 22 11:00 UTC"
  );
});
