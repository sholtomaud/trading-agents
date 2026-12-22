import { test } from 'node:test';
import assert from 'node:assert';
import type { FloorRiskCalls } from '../../contract/types.ts';
import { callRows } from '../src/services/risk-calls-view.ts';
import { positionRow } from '../src/services/floor-risk-view.ts';

type Call = FloorRiskCalls['traders'][number];
const call = (over: Partial<Call> = {}): Call => ({
  date: '2026-12-22', trader_id: 'directional-top1', trader_name: 'Directional Top 1', action: 'hold', reason: 'Why.',
  kept: 1, hedge: 0, hedge_usd: 0, invested: 1, fall: 0.012, drawdown_limit: 0.1, leverage: 1, leverage_limit: 3, ...over,
});

test('each decision is said in words, with how much', () => {
  const say = (over: Partial<Call>) => callRows([call(over)])[0].decision;
  assert.strictEqual(say({}), 'Kept');
  assert.strictEqual(say({ action: 'cut', kept: 0.75 }), 'Cut to 75%');
  assert.strictEqual(say({ action: 'cut', kept: 0 }), 'Cut to cash');
  assert.strictEqual(say({ action: 'hedge', hedge: 0.2, hedge_usd: 412.4 }), 'Hedged $412');
  assert.strictEqual(say({ invested: 0 }), 'In cash');
});

test('a row says how far below its peak the trader was, against its limit', () => {
  const [r] = callRows([call({ action: 'cut', kept: 0.5, fall: 0.08 })]);
  assert.strictEqual(r.below, '8.0% of 10%');
  assert.strictEqual(r.href, '/traders/directional-top1');
  assert.strictEqual(r.tone, 'warn');
});

test("the traders' own hedge has no strategy page to link to", () => {
  const row = positionRow({ strategy_id: '', strategy_name: 'BTC hedge', traders: 2, symbol: 'BTCUSDT', market: 'perp', side: 'short',
    value: 500, share: 0.05, entry_time: '2026-12-22T00:00:00Z', entry_price: null, mark_price: null, hedged: true });
  assert.strictEqual(row.href, null);
  assert.strictEqual(row.name, 'Short BTC');
});
