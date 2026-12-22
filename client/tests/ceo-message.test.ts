import { test, describe } from 'node:test';
import assert from 'node:assert';
import { ceoMessage } from '../src/services/ceo-view.ts';

describe('ceoMessage', () => {
  test('a 503 says the treasury is not running yet, and the page fills in by itself', () => {
    const m = ceoMessage('starting', 'headline');
    assert.strictEqual(m.title, 'The treasury is not running yet');
    assert.match(m.text, /fills in by itself/);
  });

  test('a 404 says this server has no such view', () => {
    assert.deepStrictEqual(ceoMessage('missing', 'runway'), {
      title: 'No runway on this server',
      text: 'This server does not offer the runway yet (HTTP 404). It may be an older version.',
    });
  });

  test('no server says so', () => {
    assert.strictEqual(ceoMessage('offline', 'treasury').title, 'Server unreachable');
  });
});
