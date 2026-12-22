import { test, describe } from 'node:test';
import assert from 'node:assert';
import { levelTitle, pendingNote, asOfText } from '../src/services/map-model.ts';

describe('map view text', () => {
  test('the top level is the headline; others name the node they open', () => {
    assert.strictEqual(levelTitle(null), 'The five headline numbers');
    assert.strictEqual(levelTitle({ label: 'Runway' }), 'Inside Runway');
  });

  test('a floor being fetched, or not available, says so', () => {
    assert.strictEqual(pendingNote('Directional', 'loading'), 'Loading Directional…');
    assert.match(pendingNote('Directional', 'starting'), /not ready yet/);
    assert.match(pendingNote('Directional', 'missing'), /no such floor/i);
    assert.match(pendingNote('Directional', 'offline'), /could not be reached/);
  });

  test('as of: the date and time in UTC, or why there is none', () => {
    assert.strictEqual(asOfText('2026-12-15T06:30:00Z'), 'As of 2026-12-15 06:30 UTC');
    assert.strictEqual(asOfText('2026-12-15'), 'As of 2026-12-15');
    assert.strictEqual(asOfText(null), 'As of: unknown (no complete day yet)');
  });
});
