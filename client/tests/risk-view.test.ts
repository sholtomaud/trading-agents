import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { Trial } from '../../contract/types.ts';
import { riskKpis, trialRiskStats } from '../src/services/risk-view.ts';
import { carry, hourly, trend, waiting } from './fixtures/paper-trials.ts';

const byLabel = (rows: { label: string; value: string; sub: string }[]) =>
  Object.fromEntries(rows.map((r) => [r.label, `${r.value} | ${r.sub}`]));

describe('riskKpis', () => {
  test('deepest drawdown, open notional, fees and funding across the trials', () => {
    const fees = (t: Trial, f: number): Trial => ({ ...t, fees_paid: f });
    const k = byLabel(riskKpis([fees(carry, 38), fees(hourly, 100), fees(trend, 0)]));
    assert.match(k['Deepest drawdown'], /^\d+\.\d\d% \| .+$/);
    assert.match(k['Open notional'], /^\$\d[\d,]* \| \d\.\d\d× of \$[\d,]+ equity$/);
    assert.strictEqual(k['Fees paid'], '$138.00 | 0.46% of $30,000 capital');
    assert.strictEqual(k['Funding'], '1 estimated | funding carry BTC+ETH');
  });

  test('before any completed day', () => {
    const k = byLabel(riskKpis([waiting(trend)]));
    assert.strictEqual(k['Deepest drawdown'], '— | no completed day yet');
    assert.strictEqual(k['Funding'], 'none estimated | every mark uses published funding');
  });
});

describe('trialRiskStats', () => {
  const series = (...values: number[]): [string, number][] =>
    values.map((v, i) => [`2026-12-${String(i + 1).padStart(2, '0')}`, v]);

  test('drawdown, worst day, VaR status, exposure and fees for one trial', () => {
    const t: Trial = { ...hourly, equity: series(10000, 11000, 9900, 10450), fees_paid: 126.74 };
    const s = byLabel(trialRiskStats(t)!);
    assert.strictEqual(s['Current drawdown'], '5.00% | below the peak of $11,000');
    assert.strictEqual(s['Max drawdown'], '10.00% | since 2026-12-01');
    assert.strictEqual(s['Worst day'], '−10.00% on Dec 3 | of 3 daily returns');
    assert.strictEqual(s['1-day VaR (95%)'], '— | needs 20 daily returns, has 3');
    assert.match(s['Open notional'], /^\$16,591 \| 1\.59× equity$/);
    assert.strictEqual(s['Fees paid'], '$126.74 | 1.27% of capital');
    assert.strictEqual(s['Funding'], undefined);
  });

  test('a trial that never fell has no worst day', () => {
    const s = byLabel(trialRiskStats({ ...trend, equity: series(10000, 10000, 10100) })!);
    assert.strictEqual(s['Worst day'], 'no down day | of 2 daily returns');
  });

  test('a historical VaR once there are 20 daily returns', () => {
    const values = [10000];
    for (let i = 0; i < 20; i++) values.push(values.at(-1)! * (i === 3 ? 0.9 : i === 7 ? 0.95 : 1.01));
    const t: Trial = { ...trend, equity: values.map((v, i) => [`2026-11-${String(i + 1).padStart(2, '0')}`, v]) };
    const s = byLabel(trialRiskStats(t)!);
    assert.strictEqual(s['1-day VaR (95%)'], '5.00% | historical, from 20 daily returns');
  });

  test('carry shows whether its funding is estimated', () => {
    assert.strictEqual(byLabel(trialRiskStats(carry)!)['Funding'], 'estimated | until Binance publishes the month');
    assert.strictEqual(
      byLabel(trialRiskStats({ ...carry, estimated: false })!)['Funding'],
      'published | from Binance funding files'
    );
  });

  test('nothing before the first completed day', () => {
    assert.strictEqual(trialRiskStats(waiting(hourly)), null);
  });
});
