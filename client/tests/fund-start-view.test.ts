import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { FundStart } from '../../contract/types.ts';
import { confirmText, earlierHtml, readStart, startedText, totalText } from '../src/services/fund-start-view.ts';

const s = (over: Partial<FundStart> = {}): FundStart => ({
  directional: 10000, market_neutral: 10000, total: 20000, start: '2026-12-01', reset_at: null, earliest: '2026-12-01',
  latest: '2026-12-15', earlier: [], ...over,
});

describe('startedText', () => {
  test('the amount, the day and the split', () => {
    assert.strictEqual(startedText(s()), 'This fund started with $20,000 on Dec 1, 2026: $10,000 Directional and $10,000 Market-neutral.');
  });
  test('a start picked after the fact says so', () => {
    const t = startedText(s({ start: '2026-12-10', reset_at: '2026-12-19T10:00:00Z' }));
    assert.ok(t.endsWith('You set this on Dec 19, 2026.'), t);
  });
  test('no marked day yet', () => {
    assert.ok(startedText(s({ start: null })).startsWith('This fund starts with $20,000'));
  });
});

describe('readStart', () => {
  const raw = { directional: '$30,000', market_neutral: '5000', start: '2026-12-10' };
  test('amounts with dollar signs and commas', () => {
    assert.deepStrictEqual(readStart(raw, s()), { ok: true, body: { directional: 30000, market_neutral: 5000, start: '2026-12-10' } });
  });
  test('each wrong field says what to enter', () => {
    const r = readStart({ directional: '0', market_neutral: 'abc', start: '2026-12-16' }, s());
    assert.ok(!r.ok);
    assert.deepStrictEqual(Object.keys(r.errors), ['directional', 'market_neutral', 'start']);
    assert.ok(r.errors.start?.includes('Dec 1, 2026 to Dec 15, 2026'));
    assert.ok(!readStart({ ...raw, start: '' }, s()).ok);
  });
});

describe('totalText and confirmText', () => {
  test('the total follows what is typed', () => {
    assert.strictEqual(totalText('30,000', '5000'), 'Total $35,000');
    assert.strictEqual(totalText('', '5000'), '');
  });
  test('the confirmation names the new start and what is kept', () => {
    const t = confirmText({ directional: 30000, market_neutral: 5000, start: '2026-12-10' });
    assert.ok(t.includes('$35,000') && t.includes('Dec 10, 2026') && t.includes('kept'));
  });
});

describe('earlierHtml', () => {
  test('nothing before a reset', () => assert.strictEqual(earlierHtml([]), ''));
  test('what each fund started and ended with', () => {
    const html = earlierHtml([
      { start: '2026-12-01', end: '2026-12-15', replaced_at: '2026-12-19T10:00:00Z', capital: 20000, owner_money: 2500, worth: 22400, change: -100 },
    ]);
    for (const x of ['Dec 1, 2026', 'Dec 15, 2026', '$20,000', '$22,400', '−$100', '+$2,500 added']) assert.ok(html.includes(x), x);
  });
});
