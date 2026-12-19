import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { PriceData, TickerItem } from '../../contract/types.ts';
import { flashDirection, symbolLabel, tickerHealth, tickerRows } from '../src/services/ticker.ts';

const item = (symbol: string, price: number | null, open_24h: number | null = null, t: string | null = null): TickerItem => ({
  symbol,
  price,
  open_24h,
  t,
});
const live = (symbol: string, close: number, t: string): PriceData => ({ symbol, close, t });

describe('symbolLabel', () => {
  test('drops the USDT quote', () => {
    assert.strictEqual(symbolLabel('BTCUSDT'), 'BTC');
    assert.strictEqual(symbolLabel('SOLUSDT'), 'SOL');
    assert.strictEqual(symbolLabel('ETHBTC'), 'ETHBTC');
    assert.strictEqual(symbolLabel('USDT'), 'USDT');
  });
});

describe('tickerRows', () => {
  test('from GET /api/ticker, with the 24 h change where the open is known', () => {
    const rows = tickerRows([item('BTCUSDT', 50000, 48000, '2026-12-16T09:00:00Z'), item('ETHUSDT', 1431.96)], {});
    assert.deepStrictEqual(rows, [
      { symbol: 'BTCUSDT', label: 'BTC', value: 50000, price: '$50,000.00', change: '+4.17%', tone: 'up' },
      { symbol: 'ETHUSDT', label: 'ETH', value: 1431.96, price: '$1,431.96', change: null, tone: 'flat' },
    ]);
  });

  test('a falling price is down, a missing one is a dash', () => {
    const rows = tickerRows([item('BTCUSDT', 47000, 48000), item('SOLUSDT', null, 100)], {});
    assert.strictEqual(rows[0].change, '−2.08%');
    assert.strictEqual(rows[0].tone, 'down');
    assert.strictEqual(rows[1].price, '—');
    assert.strictEqual(rows[1].change, null);
  });

  test('a newer stream price replaces the polled one and keeps the 24 h open', () => {
    const rows = tickerRows([item('BTCUSDT', 50000, 48000, '2026-12-16T09:00:00Z')], {
      BTCUSDT: live('BTCUSDT', 49000, '2026-12-16T09:01:00Z'),
    });
    assert.strictEqual(rows[0].value, 49000);
    assert.strictEqual(rows[0].change, '+2.08%');
  });

  test('an older stream price does not replace a newer polled one', () => {
    const rows = tickerRows([item('BTCUSDT', 50000, null, '2026-12-16T09:05:00Z')], {
      BTCUSDT: live('BTCUSDT', 49000, '2026-12-16T09:01:00Z'),
    });
    assert.strictEqual(rows[0].value, 50000);
  });

  test('symbols only the stream knows are added after the polled ones, in order', () => {
    const rows = tickerRows([item('ETHUSDT', 1400)], {
      SOLUSDT: live('SOLUSDT', 100, '2026-12-16T09:00:00Z'),
      BTCUSDT: live('BTCUSDT', 49000, '2026-12-16T09:00:00Z'),
    });
    assert.deepStrictEqual(
      rows.map((r) => r.label),
      ['ETH', 'BTC', 'SOL']
    );
  });

  test('nothing at all is no rows', () => {
    assert.deepStrictEqual(tickerRows([], {}), []);
  });
});

describe('tickerHealth', () => {
  const base = { connection: 'live' as const, streamFeed: 'ok' as const, tickerFeed: 'ok' as const, simulated: false, rows: 2 };

  test('live and ok: no marker', () => {
    assert.deepStrictEqual(tickerHealth(base), { stale: false, text: null, simulated: false });
  });

  test('a lagging or down feed marks the prices stale', () => {
    assert.deepStrictEqual(tickerHealth({ ...base, streamFeed: 'lagging' }), {
      stale: true,
      text: 'Prices stale · feed lagging',
      simulated: false,
    });
    assert.strictEqual(tickerHealth({ ...base, streamFeed: 'down' }).text, 'Prices stale · feed down');
  });

  test('the stream status wins while connected; the polled feed otherwise', () => {
    assert.strictEqual(tickerHealth({ ...base, streamFeed: 'ok', tickerFeed: 'down' }).stale, false);
    assert.strictEqual(
      tickerHealth({ ...base, connection: 'connecting', streamFeed: null, tickerFeed: 'lagging' }).text,
      'Prices stale · feed lagging'
    );
  });

  test('an offline server marks them stale', () => {
    assert.deepStrictEqual(tickerHealth({ ...base, connection: 'offline' }), {
      stale: true,
      text: 'Prices stale · server offline',
      simulated: false,
    });
  });

  test('no prices says so instead of showing anything', () => {
    assert.deepStrictEqual(tickerHealth({ ...base, rows: 0 }), {
      stale: false,
      text: 'No prices from the feed yet',
      simulated: false,
    });
    assert.strictEqual(tickerHealth({ ...base, rows: 0, streamFeed: 'down' }).text, 'Prices stale · feed down');
  });

  test('the fake feed is labelled simulated', () => {
    assert.deepStrictEqual(tickerHealth({ ...base, simulated: true }), {
      stale: false,
      text: 'Simulated prices (fake feed)',
      simulated: true,
    });
  });
});

describe('flashDirection', () => {
  test('up, down, or nothing', () => {
    assert.strictEqual(flashDirection(100, 101), 'up');
    assert.strictEqual(flashDirection(100, 99), 'down');
    assert.strictEqual(flashDirection(100, 100), null);
    assert.strictEqual(flashDirection(undefined, 100), null);
    assert.strictEqual(flashDirection(100, null), null);
  });
});
