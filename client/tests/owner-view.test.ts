import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { CapitalFlow, OwnerAnswer } from '../../contract/types.ts';
import { flowAmount, flowsHtml, ownerAt, ownerHtml } from '../src/services/owner-view.ts';

const a = (over: Partial<OwnerAnswer> = {}): OwnerAnswer => ({
  key: 'add', question: 'Do you need to put more money in?', answer: 'Yes: about $2,000 by Mar 22, 2027',
  why: 'The fund keeps 6 months of costs <in> reserve.', status: 'warn', link: '/ceo/runway', link_text: 'Runway', ...over,
});

describe('ownerHtml', () => {
  test('question, answer first and bold, the reason, and a link, escaped', () => {
    const html = ownerHtml([a()]);
    assert.ok(html.includes('<dt>Do you need to put more money in?</dt>'));
    assert.ok(html.includes('<strong class="owner-answer">Yes: about $2,000 by Mar 22, 2027</strong>'));
    assert.ok(html.includes('6 months of costs &lt;in&gt; reserve'));
    assert.ok(html.includes('href="/ceo/runway"'));
    assert.ok(html.includes('data-status="warn"'));
    assert.ok(html.indexOf('owner-answer') < html.indexOf('owner-why'));
  });
  test('no link when the server gives none', () => {
    assert.ok(!ownerHtml([a({ link: null, link_text: null })]).includes('href='));
  });
});

describe('flowAmount', () => {
  test('in is positive, out negative, commas and dollar signs allowed', () => {
    assert.deepStrictEqual(flowAmount('in', '$2,500'), { ok: true, usd: 2500 });
    assert.deepStrictEqual(flowAmount('out', '100.5'), { ok: true, usd: -100.5 });
  });
  test('nothing, zero or text is refused with a reason', () => {
    for (const t of ['', '0', 'abc', '-5']) assert.strictEqual(flowAmount('in', t).ok, false, t);
  });
});

describe('flowsHtml', () => {
  test('newest first as given, signed amounts and notes', () => {
    const flows: CapitalFlow[] = [
      { id: 2, ts: '2026-12-22T10:00:00Z', usd: -100, note: 'advance' },
      { id: 1, ts: '2026-12-20T10:00:00Z', usd: 2500, note: '' },
    ];
    const html = flowsHtml(flows);
    assert.ok(html.indexOf('−$100') < html.indexOf('+$2,500'));
    assert.ok(html.includes('advance'));
    assert.ok(flowsHtml([]).includes('No money put in or taken out yet'));
  });
});

describe('ownerAt', () => {
  test("names the books' day, never the clock", () => {
    assert.strictEqual(ownerAt('2026-12-15'), "From the fund's books to the close of Dec 15, 2026, with today's settings and money.");
    assert.strictEqual(ownerAt(null), 'The fund has no closed day yet.');
  });
});
