import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { StudyPay } from '../../contract/types.ts';
import { payAnswer, payRows, payRule, paySteps } from '../src/services/study-pay.ts';

const step = (after_tax: number, before_tax: number, monthly_usd: number, needed: number | null) => ({ after_tax, before_tax, monthly_usd, needed });
const pay: StudyPay = {
  goal: 100000, currency: 'AUD', usd_rate: 0.65, funds: 1000, days: 365, yearly_gain: 0.081, running_monthly: 60, reserve_months: 6,
  steps: [step(0, 0, 0, 8888.89), step(50000, 59588.24, 3227.7, 487062), step(100000, 133117.65, 7210.54, 1077117)],
  rows: [{ invested: 20000, funds: [950, 0, 0], left: 20900 }, { invested: 1000000, funds: [999, 950, 4], left: 1020000 }],
};
const losing: StudyPay = { ...pay, yearly_gain: -0.0123, steps: pay.steps.map((s) => ({ ...s, needed: null })) };

describe('can the fund pay you', () => {
  test('the answer is the money a typical fund needs, in round numbers', () => {
    assert.strictEqual(payAnswer(pay), 'The typical simulated fund made 8.1% in a year before costs. At that rate, hosting needs $8,890 invested, and your full pay needs $1,080,000.');
  });

  test('when trading loses, no amount is enough and it says why', () => {
    assert.match(payAnswer(losing), /^Not yet, however much you invest\. In the typical simulated fund, trading lost 1\.2% over a year before any costs/);
    assert.match(payAnswer({ ...losing, yearly_gain: 0 }), /trading made nothing/);
    assert.strictEqual(payRows(losing).length, 2);
  });

  test('columns go from hosting to the full pay, rows by money invested', () => {
    assert.deepStrictEqual(paySteps(pay), ['Hosting', 'A$50k', 'A$100k']);
    const rows = payRows(pay);
    assert.deepStrictEqual(rows.map((r) => r.label), ['$20k', '$1M', 'Typical fund needs']);
    assert.deepStrictEqual(rows[2].cells.map((c) => c.text), ['$8.89k', '$487k', '$1.08M']);
    assert.deepStrictEqual(rows[1].cells, [{ text: '>99%', good: true }, { text: '95%', good: true }, { text: '<1%', good: false }]);
    assert.deepStrictEqual(rows[0].cells.map((c) => c.text), ['95%', '0%', '0%']);
  });

  test('the rule says when pay goes up and what it is before tax', () => {
    assert.match(payRule(pay), /after 365 days\. Hosting comes first, and you start on no pay\..*covers 6 months of hosting.*A\$100,000 after tax is about A\$133,118 before tax, \$7,211 a month in US dollars\.$/);
    assert.match(payRule({ ...pay, currency: 'USD' }), /\$100,000 after tax is about \$133,118 before tax\.$/);
  });
});
