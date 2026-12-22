import { test, describe } from 'node:test';
import assert from 'node:assert';
import {
  money,
  pct,
  price,
  trend,
  escapeHtml,
  formatEventTime,
  formatLongDate,
} from '../src/services/format.ts';

// Ported from velez-agent HomeStyle.money / HomeStyle.pct, plus the web app's own helpers.
describe('money', () => {
  test('whole dollars with grouping', () => {
    assert.strictEqual(money(10245.72), '$10,246');
    assert.strictEqual(money(9980.7), '$9,981');
    assert.strictEqual(money(30000), '$30,000');
    assert.strictEqual(money(0), '$0');
  });

  test('signed amounts use + and a real minus sign', () => {
    assert.strictEqual(money(245.72, { signed: true }), '+$246');
    assert.strictEqual(money(-19.3, { signed: true }), '−$19');
    assert.strictEqual(money(1234567.4, { signed: true }), '+$1,234,567');
  });

  test('a signed amount that rounds to zero has no sign', () => {
    assert.strictEqual(money(0, { signed: true }), '$0');
    assert.strictEqual(money(0.4, { signed: true }), '$0');
    assert.strictEqual(money(-0.4, { signed: true }), '$0');
  });

  test('an unsigned negative amount still shows its minus sign', () => {
    assert.strictEqual(money(-753.62), '−$754');
  });

  test('optional cents', () => {
    assert.strictEqual(money(46428.74, { decimals: 2 }), '$46,428.74');
    assert.strictEqual(money(-344.58, { signed: true, decimals: 2 }), '−$344.58');
  });

  test('missing values show a dash', () => {
    assert.strictEqual(money(null), '—');
    assert.strictEqual(money(Number.NaN), '—');
  });
});

describe('pct', () => {
  test('signed by default, two decimals, from a fraction', () => {
    assert.strictEqual(pct(0.024572), '+2.46%');
    assert.strictEqual(pct(-0.00193), '−0.19%');
    assert.strictEqual(pct(0), '+0.00%');
    assert.strictEqual(pct(-0.1952), '−19.52%');
  });

  test('unsigned shows the magnitude (drawdown)', () => {
    assert.strictEqual(pct(0.010938, { signed: false }), '1.09%');
    assert.strictEqual(pct(0, { signed: false }), '0.00%');
  });

  test('a signed value that rounds to zero is +0.00%', () => {
    assert.strictEqual(pct(-0.00001), '+0.00%');
  });

  test('missing values show a dash', () => {
    assert.strictEqual(pct(null), '—');
    assert.strictEqual(pct(undefined), '—');
  });
});

describe('price', () => {
  test('two decimals with grouping, no sign', () => {
    assert.strictEqual(price(48240.183), '$48,240.18');
    assert.strictEqual(price(1431.96), '$1,431.96');
  });
});

describe('trend', () => {
  // HomeStyle.signed: within half a cent of zero is neutral.
  test('up, down or flat', () => {
    assert.strictEqual(trend(245.72), 'up');
    assert.strictEqual(trend(-19.3), 'down');
    assert.strictEqual(trend(0.004), 'flat');
    assert.strictEqual(trend(-0.004), 'flat');
    assert.strictEqual(trend(null), 'flat');
  });

  test('takes a custom dead band for fractions', () => {
    assert.strictEqual(trend(0.00004, 0.00005), 'flat');
    assert.strictEqual(trend(0.0001, 0.00005), 'up');
  });
});

describe('escapeHtml', () => {
  test('escapes markup characters', () => {
    assert.strictEqual(
      escapeHtml(`<a href="x">Tom & 'Jerry'</a>`),
      '&lt;a href=&quot;x&quot;&gt;Tom &amp; &#39;Jerry&#39;&lt;/a&gt;'
    );
  });
});

describe('dates (always UTC)', () => {
  test('event time as a short UTC label', () => {
    assert.strictEqual(formatEventTime('2026-12-13T07:00:00Z'), 'Dec 13 07:00');
    assert.strictEqual(formatEventTime('2026-12-16T23:59:59+00:00'), 'Dec 16 23:59');
  });

  test('an unparseable time is shown as given', () => {
    assert.strictEqual(formatEventTime('soon'), 'soon');
  });

  test('long date for the page header', () => {
    assert.strictEqual(
      formatLongDate(Date.UTC(2026, 11, 16, 12)),
      'Wednesday, December 16, 2026'
    );
  });
});
