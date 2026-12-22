import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { GlossaryEntry } from '../../contract/types.ts';
import type { Loaded } from '../src/services/api.ts';
import { GlossaryCache, bubbleLines, glossaryAttrs } from '../src/services/glossary.ts';

const entry = (over: Partial<GlossaryEntry> = {}): GlossaryEntry => ({
  key: 'runway',
  term: 'Runway',
  definition: 'Months until the fund cannot cover its costs.',
  formula: null,
  unit: 'months',
  ...over,
});

describe('GlossaryCache', () => {
  test('fetches once, however many lookups and concurrent callers', async () => {
    let calls = 0;
    const cache = new GlossaryCache(async (): Promise<Loaded<GlossaryEntry[]>> => {
      calls += 1;
      return { state: 'ok', data: [entry(), entry({ key: 'cost_ratio', term: 'Cost ratio' })] };
    });
    const [a, b] = await Promise.all([cache.lookup('runway'), cache.lookup('cost_ratio')]);
    assert.strictEqual(a?.term, 'Runway');
    assert.strictEqual(b?.term, 'Cost ratio');
    assert.strictEqual(await cache.lookup('nope'), null);
    assert.strictEqual(calls, 1);
  });

  test('a failed load is not cached: the next lookup tries again', async () => {
    let calls = 0;
    const cache = new GlossaryCache(async (): Promise<Loaded<GlossaryEntry[]>> => {
      calls += 1;
      return calls === 1 ? { state: 'starting' } : { state: 'ok', data: [entry()] };
    });
    assert.strictEqual(await cache.lookup('runway'), null);
    assert.strictEqual(cache.unavailable, 'starting');
    assert.strictEqual((await cache.lookup('runway'))?.term, 'Runway');
    assert.strictEqual(cache.unavailable, null);
    assert.strictEqual(calls, 2);
  });

  test('lookup is case-insensitive on the key', async () => {
    const cache = new GlossaryCache(async () => ({ state: 'ok', data: [entry({ key: 'Net_Cash_Flow' })] }));
    assert.ok(await cache.lookup('net_cash_flow'));
  });
});

describe('bubbleLines', () => {
  test('term, definition, then formula and unit when there are any', () => {
    assert.deepStrictEqual(bubbleLines(entry({ formula: 'liquid ÷ monthly costs' })), {
      term: 'Runway',
      definition: 'Months until the fund cannot cover its costs.',
      extra: ['Formula: liquid ÷ monthly costs', 'Unit: months'],
    });
    assert.deepStrictEqual(bubbleLines(entry({ unit: null })).extra, []);
  });
});

describe('glossaryAttrs', () => {
  test('marks an element as a focusable definition trigger, escaped', () => {
    assert.strictEqual(glossaryAttrs('runway'), ' data-glossary="runway" tabindex="0"');
    assert.strictEqual(glossaryAttrs('a"b'), ' data-glossary="a&quot;b" tabindex="0"');
    assert.strictEqual(glossaryAttrs(''), '');
  });
});
