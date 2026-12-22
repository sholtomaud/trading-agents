import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { LiveFund, LiveMessage } from '../../contract/types.ts';
import { liveView } from '../src/services/live-view.ts';
import { tickerPrices, tickerRows } from '../src/services/ticker.ts';

const fund = (over: Partial<LiveFund> = {}): LiveFund => ({
  mark_date: '2026-12-15', mark_equity: 20000, pnl: 45.5, equity: 20045.5, open: 2, flat: 3, unknown: 0,
  floors: [
    { id: 'directional', name: 'Directional', mark_equity: 10000, pnl: 45.5, equity: 10045.5 },
    { id: 'market_neutral', name: 'Market-neutral', mark_equity: 10000, pnl: 0, equity: 10000 },
  ],
  strategies: [
    { id: 'a', name: 'breakout · a', floor: 'directional', hedged: false, mark_equity: 10000, fund_dollars: 5000, pnl: 91, return_pct: 0.91,
      positions: [{ symbol: 'SOLUSDT', side: 'short', units: 10, price: 140.5, exposure: 1405 }] },
    { id: 'c', name: 'carry', floor: 'market_neutral', hedged: true, mark_equity: 10000, fund_dollars: 0, pnl: 0, return_pct: 0,
      positions: [
        { symbol: 'BTCUSDT', side: 'long', units: 0.1, price: 50000, exposure: 5000 },
        { symbol: 'BTCUSDT', side: 'short', units: 0.1, price: 50000, exposure: 5000 },
      ] },
  ],
  ...over,
});
const msg = (over: Partial<LiveMessage> = {}): LiveMessage => ({
  v: 0, ts: '2026-12-16T09:30:00Z', feed: 'ok', feed_kind: 'binance', simulated: false, live: true, prices: [], fund: fund(), ...over,
});

describe('liveView', () => {
  test('nothing to show without a feed or before the positions are read', () => {
    assert.strictEqual(liveView(null), null);
    assert.strictEqual(liveView(msg({ feed_kind: 'none' })), null);
    assert.strictEqual(liveView(msg({ fund: null })), null);
  });

  test('the fund, its floors and its open positions at live prices', () => {
    const v = liveView(msg())!;
    assert.strictEqual(v.status, 'Live');
    assert.deepStrictEqual(v.tiles.map((t) => [t.label, t.value, t.tone]), [
      ['Fund now', '$20,045.50', 'flat'],
      ['Since the last daily mark', '+$45.50', 'up'],
      ['Directional', '+$45.50', 'up'],
      ['Market-neutral', '$0.00', 'flat'],
    ]);
    assert.match(v.tiles[1].sub, /close of 2026-12-15/);
    assert.deepStrictEqual(v.rows.map((r) => [r.name, r.position, r.price, r.exposure, r.pnl, r.held]), [
      ['breakout · a', 'Short SOL', '$140.50', '$1,405', '+$91.00', '$5,000'],
      ['carry', 'Hedged BTC', '$50,000.00', '$10,000', '$0.00', 'none'],
    ]);
    assert.strictEqual(v.summary, '2 strategies hold a position, 3 hold nothing.');
  });

  test('says why the fund stands still when its money is in no open position', () => {
    const f = fund({ pnl: 0, equity: 20000 });
    f.strategies[0].fund_dollars = 0;
    assert.match(liveView(msg({ fund: f }))!.note!, /no fund money is in an open position/i);
    assert.strictEqual(liveView(msg())!.note, null);
  });

  test('without fresh prices the numbers are dashes and the status says so', () => {
    const f = fund({ pnl: null, equity: null, unknown: 1 });
    f.strategies[0].pnl = null;
    f.strategies[0].positions[0].price = null;
    f.strategies[0].positions[0].exposure = null;
    const v = liveView(msg({ live: false, feed: 'down', fund: f }))!;
    assert.strictEqual(v.status, 'Feed down, reconnecting');
    assert.deepStrictEqual([v.tiles[0].value, v.tiles[1].value, v.rows[0].price, v.rows[0].exposure, v.rows[0].pnl], ['—', '—', '—', '—', '—']);
    assert.match(v.summary, /1 not known/);
  });

  test('replayed prices are called simulated', () => {
    assert.strictEqual(liveView(msg({ simulated: true, feed_kind: 'fake' }))!.status, 'Simulated prices');
  });
});

describe('the tape on live prices', () => {
  const polled = [{ symbol: 'SOLUSDT', price: 100, open_24h: 100, t: '2026-12-16T09:00:00Z' }];
  test('live prices replace the polled ones; without them the polled ones stay', () => {
    const live = msg({ prices: [{ symbol: 'SOLUSDT', price: 141, open_24h: 100, t: '2026-12-16T09:30:00Z' }] });
    assert.strictEqual(tickerPrices(polled, live)[0].price, 141);
    assert.strictEqual(tickerPrices(polled, null)[0].price, 100);
    const empty = msg({ prices: [{ symbol: 'SOLUSDT', price: null, open_24h: null, t: null }] });
    assert.strictEqual(tickerPrices(polled, empty)[0].price, 100);
  });
  test('a coin worth cents shows enough digits to see it move', () => {
    const at = (p: number) => tickerRows([{ symbol: 'DOGEUSDT', price: p, open_24h: null, t: null }], {})[0].price;
    assert.strictEqual(at(0.13421), '$0.13421');
    assert.strictEqual(at(0.00001234), '$0.00001234');
    assert.strictEqual(at(1.5), '$1.50');
  });
});
