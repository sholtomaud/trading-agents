import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { DeskDetail, LiveFund, LiveMessage } from '../../contract/types.ts';
import { liveView } from '../src/services/live-view.ts';
import { deskFacts } from '../src/services/desk-view.ts';

const fund = (over: Partial<LiveFund> = {}): LiveFund => ({
  mark_date: '2026-12-21', mark_equity: 20000, pnl: -9.48, equity: 19990.52, open: 0, flat: 2, unknown: 0, floors: [], strategies: [],
  idle: [
    { id: 't', name: 'trend', floor: 'directional', fund_dollars: 6000, fund_pnl: 0, trades: 0, waiting_for: 'it buys later',
      next_decision_at: '2026-12-23T00:00:00Z' },
    { id: 'h', name: 'hourly', floor: 'directional', fund_dollars: 0, fund_pnl: -9.48, trades: 2, waiting_for: null, next_decision_at: null },
  ],
  trades: 2, ...over,
});
const msg = (f: LiveFund): LiveMessage => ({
  v: 0, ts: '2026-12-22T09:30:00Z', feed: 'ok', feed_kind: 'binance', simulated: false, live: true, prices: [], fund: f,
});

describe('strategies holding nothing', () => {
  test('each says why, its money, its next decision and what it made since the mark', () => {
    const v = liveView(msg(fund()))!;
    assert.deepStrictEqual(v.idle.map((r) => [r.name, r.why, r.next, r.pnl, r.held]), [
      ['trend', 'It buys later.', 'Dec 23 00:00 UTC', '$0.00', '$6,000'],
      ['hourly', 'No trade signal at its last decision.', '—', '−$9.48', 'none'],
    ]);
    assert.match(v.summary, /2 trades since the last daily mark\.$/);
  });

  test('a number that came from closed trades is not called standing still', () => {
    assert.match(liveView(msg(fund()))!.note!, /trades already closed/);
    assert.match(liveView(msg(fund({ pnl: 0, trades: 0 })))!.note!, /stands still/);
  });

  test('a server without the list shows none', () => {
    const f = fund();
    delete f.idle;
    delete f.trades;
    assert.deepStrictEqual(liveView(msg(f))!.idle, []);
  });

  test("the strategy's own page says what it waits for", () => {
    const d = { status: 'flat', legs: [], cadence: 'every day', last_decision_at: null, next_decision_at: null, live: true,
      equity: 1, waiting_for: 'it buys later' } as unknown as DeskDetail;
    assert.strictEqual(deskFacts(d).at(-1)!.value, 'None: it is in cash. It buys later.');
  });
});
