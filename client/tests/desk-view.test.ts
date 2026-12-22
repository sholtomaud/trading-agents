import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { DeskDetail } from '../../contract/types.ts';
import { Api } from '../src/services/api.ts';
import { deskFacts, deskLine, deskTrades } from '../src/services/desk-view.ts';

const desk = (over: Partial<DeskDetail> = {}): DeskDetail => ({
  id: 'breakout-r2-0078', name: 'breakout · r2-0078', floor: 'directional', family: 'breakout',
  status: 'holding', reason: null, interval: '4h', cadence: 'every 4 hours',
  last_decision_at: '2026-12-22T08:00:00Z', next_decision_at: '2026-12-22T12:00:00Z', late: false,
  equity: 9945.12, trade_count: 1, live: true,
  legs: [{
    strategy_id: 'breakout-r2-0078', floor: 'directional', symbol: 'BTCUSDT', market: 'perp', side: 'short', units: 0.05,
    notional: 5000, share: 0.503, entry_time: '2026-12-21T04:00:00Z', entry_price: 101000, mark_price: 100000,
    ref_price: 100000, spot_ref_price: null, as_of: '2026-12-22T08:00:00Z',
  }],
  trades: [{
    symbol: 'BTCUSDT', side: 'short', entry_at: '2026-12-21T04:00:00Z', exit_at: null, entry_price: 101000,
    exit_price: null, notional: 5050, pnl: null, exposure_after: null, recorded_at: '2026-12-21T04:00:02Z',
  }],
  ...over,
});

describe('the live desk of one strategy', () => {
  test('says how often it decides and what it holds', () => {
    assert.match(deskLine(desk()), /decides every 4 hours/i);
    const facts = Object.fromEntries(deskFacts(desk()).map((f) => [f.label, f.value]));
    assert.strictEqual(facts['Decides'], 'Every 4 hours');
    assert.strictEqual(facts['Last decision'], 'Dec 22 08:00 UTC');
    assert.strictEqual(facts['Next decision'], 'Dec 22 12:00 UTC');
    assert.strictEqual(facts['Position'], 'Short $5,000 of BTCUSDT perp (50.3% of its equity)');
  });

  test('flat, waiting, late and recorded each say so', () => {
    assert.strictEqual(deskFacts(desk({ status: 'flat', legs: [] })).at(-1)!.value, 'None: it is in cash');
    assert.match(deskLine(desk({ status: 'waiting', reason: 'no BTCUSDT perp prices yet', legs: [] })), /Waiting: no BTCUSDT perp prices yet/);
    assert.match(deskLine(desk({ late: true })), /late/);
    assert.match(deskLine(desk({ live: false })), /Recorded data/);
  });

  test('trades, newest first, open ones without an exit', () => {
    const [t] = deskTrades(desk());
    assert.deepStrictEqual([t.side, t.symbol, t.entry, t.exit, t.pnl], ['Short', 'BTCUSDT', 'Dec 21 04:00 at 101,000.00', 'Open', '—']);
    const [c] = deskTrades(desk({ trades: [{ ...desk().trades[0], exit_at: '2026-12-22T08:00:00Z', exit_price: 100000, pnl: -13.4 }] }));
    assert.deepStrictEqual([c.exit, c.pnl, c.tone], ['Dec 22 08:00 at 100,000.00', '−$13.40', 'down']);
  });

  test('a rebalancing strategy has no single exit, so its rows are not shown as open round trips', () => {
    const t = { ...desk().trades[0], side: 'long', exposure_after: 0.4 };
    assert.strictEqual(deskTrades(desk({ trades: [t] }))[0].exit, 'To 40% invested');
  });
});

test('the desk is asked for a strategy only when it is on', async () => {
  const calls: string[] = [];
  const api = (enabled: boolean) => new Api('http://h/', async (url: string) => {
    calls.push(url);
    const body = url.endsWith('/strategies') ? { enabled, live: true, strategies: enabled ? [{ id: 'a' }] : [] } : { id: 'a' };
    return { ok: true, status: 200, json: async () => body };
  });
  assert.strictEqual(await api(false).deskStrategy('a'), null);
  assert.deepStrictEqual(await api(true).deskStrategy('a'), { id: 'a' });
  assert.strictEqual(await api(true).deskStrategy('not-there'), null);
  assert.strictEqual(calls.filter((c) => c.endsWith('/a')).length, 1);
});
