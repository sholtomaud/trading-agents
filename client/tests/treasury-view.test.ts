import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { CashFlowPoint, CostLine } from '../../contract/types.ts';
import {
  breakevenText,
  cashFlowSeries,
  costKindLabel,
  costRatioText,
  costRows,
  costSourceLabel,
  reserveCoverage,
} from '../src/services/treasury-view.ts';

describe('reserveCoverage', () => {
  test('liquid over required, the bar capped at full', () => {
    const c = reserveCoverage(30000, 12000);
    assert.strictEqual(c.ratio, 2.5);
    assert.strictEqual(c.fill, 1);
    assert.strictEqual(c.text, '2.50× the reserve');
    assert.strictEqual(c.status, 'ok');
  });

  test('under the reserve is critical, a thin margin warns', () => {
    const under = reserveCoverage(6000, 12000);
    assert.strictEqual(under.ratio, 0.5);
    assert.strictEqual(under.fill, 0.5);
    assert.strictEqual(under.status, 'critical');
    assert.strictEqual(reserveCoverage(13000, 12000).status, 'warn');
    assert.strictEqual(reserveCoverage(15000, 12000).status, 'ok');
  });

  test('no reserve required: unknown with a reason, not infinite', () => {
    const c = reserveCoverage(5000, 0);
    assert.strictEqual(c.ratio, null);
    assert.strictEqual(c.fill, 0);
    assert.strictEqual(c.status, 'unknown');
    assert.match(c.text, /no reserve/i);
  });

  test('negative liquid capital fills nothing', () => {
    const c = reserveCoverage(-100, 1000);
    assert.strictEqual(c.fill, 0);
    assert.strictEqual(c.status, 'critical');
  });
});

describe('labels', () => {
  test('cost kinds and sources in words', () => {
    assert.strictEqual(costKindLabel('exchange_fees'), 'Exchange fees');
    assert.strictEqual(costKindLabel('tax_provision'), 'Tax provision');
    assert.strictEqual(costKindLabel('tokens'), 'LLM tokens');
    assert.strictEqual(costSourceLabel('config'), 'configured');
    assert.strictEqual(costSourceLabel('metered'), 'metered');
    assert.strictEqual(costSourceLabel('trades'), 'from trades');
    assert.strictEqual(costSourceLabel('estimate'), 'estimate');
  });

  test('cost ratio and break-even, unknown when the server has none', () => {
    assert.strictEqual(costRatioText(0.0425), '4.25% of NAV a year');
    assert.strictEqual(costRatioText(null), 'unknown');
    assert.strictEqual(breakevenText(12.5), '+12.50% a year');
    assert.strictEqual(breakevenText(null), 'unknown');
  });
});

describe('costRows', () => {
  test('largest monthly first, with a total row', () => {
    const costs: CostLine[] = [
      { kind: 'hosting', label: 'VM', monthly: 80, last_30d: 80, source: 'config' },
      { kind: 'salary', label: 'CEO salary', monthly: 5000, last_30d: 5000, source: 'config' },
      { kind: 'exchange_fees', label: 'Fees', monthly: 12.4, last_30d: 9.9, source: 'trades' },
    ];
    const r = costRows(costs);
    assert.deepStrictEqual(r.rows.map((x) => x.label), ['CEO salary', 'VM', 'Fees']);
    assert.deepStrictEqual(r.rows[2], { kind: 'Exchange fees', label: 'Fees', monthly: '$12', last30: '$10', source: 'from trades' });
    assert.deepStrictEqual(r.total, { monthly: '$5,092', last30: '$5,090' });
  });
});

describe('cashFlowSeries', () => {
  test('income, costs and net as dated points, oldest first', () => {
    const pts: CashFlowPoint[] = [
      { date: '2026-12-15', income: 20, costs: 170, net: -150 },
      { date: '2026-12-14', income: -5, costs: 170, net: -175 },
    ];
    const s = cashFlowSeries(pts);
    assert.deepStrictEqual(s.income, [['2026-12-14', -5], ['2026-12-15', 20]]);
    assert.deepStrictEqual(s.costs, [['2026-12-14', 170], ['2026-12-15', 170]]);
    assert.deepStrictEqual(s.net, [['2026-12-14', -175], ['2026-12-15', -150]]);
  });

  test('dates are trimmed to the day', () => {
    const s = cashFlowSeries([{ date: '2026-12-15T00:00:00Z', income: 1, costs: 2, net: -1 }]);
    assert.deepStrictEqual(s.net, [['2026-12-15', -1]]);
  });
});
