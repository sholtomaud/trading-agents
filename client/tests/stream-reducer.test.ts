import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { StreamMessage, Trade, Trial, Event } from '../../contract/types.ts';
import { initialStreamState, reduce, type StreamState } from '../src/services/stream-reducer.ts';
import { carry, hourly, trend, waiting } from './fixtures/paper-trials.ts';

const ts = '2026-12-16T00:00:00Z';
const status = {
  version: '0.1.0',
  mode: 'paper',
  started_at: ts,
  data_as_of: '2026-12-07',
  feed: 'ok',
  next_refresh_at: null,
} as const;

function snapshot(seq: number, server_id = 'a', trials: Trial[] = [carry, hourly, trend], events: Event[] = []): StreamMessage {
  return { v: 0, type: 'snapshot', seq, ts, data: { server_id, status, trials, events } };
}
const msg = <T extends StreamMessage['type']>(type: T, seq: number, data: unknown) =>
  ({ v: 0, type, seq, ts, data }) as StreamMessage;

function live(): StreamState {
  const r = reduce(initialStreamState(), snapshot(10));
  assert.strictEqual(r.resync, null);
  return r.state;
}
const trial = (s: StreamState, id: string) => s.trials.find((t) => t.id === id)!;

describe('stream reducer: snapshot', () => {
  test('replaces all state and records server id and seq', () => {
    const s = live();
    assert.strictEqual(s.serverId, 'a');
    assert.strictEqual(s.seq, 10);
    assert.strictEqual(s.trials.length, 3);
    assert.deepStrictEqual(s.status, status);
  });

  test('does not mutate the previous state', () => {
    const before = initialStreamState();
    const frozen = JSON.stringify(before);
    reduce(before, snapshot(1));
    assert.strictEqual(JSON.stringify(before), frozen);
  });

  test('a snapshot from a different server replaces everything, prices included, and says so', () => {
    let s = live();
    s = reduce(s, msg('price', 11, { symbol: 'BTCUSDT', t: ts, close: 1 })).state;
    const r = reduce(s, snapshot(3, 'b', [trend]));
    assert.strictEqual(r.serverChanged, true);
    assert.strictEqual(r.resync, null);
    assert.strictEqual(r.state.serverId, 'b');
    assert.strictEqual(r.state.seq, 3);
    assert.deepStrictEqual(r.state.trials.map((t) => t.id), ['trend_1d']);
    assert.deepStrictEqual(r.state.prices, {});
  });

  test('a snapshot from the same server keeps the prices', () => {
    let s = live();
    s = reduce(s, msg('price', 11, { symbol: 'BTCUSDT', t: ts, close: 1 })).state;
    const r = reduce(s, snapshot(20));
    assert.strictEqual(r.serverChanged, false);
    assert.strictEqual(r.state.prices.BTCUSDT.close, 1);
  });

  test('events are kept oldest first, at most 50', () => {
    const events: Event[] = Array.from({ length: 60 }, (_, i) => ({
      seq: 60 - i, ts, kind: 'day_closed', trial_id: null, message: `e${60 - i}`,
    }));
    const s = reduce(initialStreamState(), snapshot(60, 'a', [], events)).state;
    assert.strictEqual(s.events.length, 50);
    assert.strictEqual(s.events[0].seq, 11);
    assert.strictEqual(s.events[49].seq, 60);
  });
});

describe('stream reducer: sequence', () => {
  test('a delta before any snapshot asks for a resync', () => {
    const r = reduce(initialStreamState(), msg('heartbeat', 1, {}));
    assert.strictEqual(r.resync, 'no_snapshot');
  });

  test('the next seq is accepted; heartbeats only advance it', () => {
    const r = reduce(live(), msg('heartbeat', 11, {}));
    assert.strictEqual(r.resync, null);
    assert.strictEqual(r.state.seq, 11);
  });

  test('a gap asks for a resync and leaves state untouched', () => {
    const s = live();
    const r = reduce(s, msg('heartbeat', 12, {}));
    assert.strictEqual(r.resync, 'gap');
    assert.strictEqual(r.state, s);
  });

  test('a repeated or older seq is ignored', () => {
    const s = live();
    const r = reduce(s, msg('heartbeat', 10, {}));
    assert.strictEqual(r.resync, null);
    assert.strictEqual(r.state, s);
  });

  test('an unknown message type advances seq and changes nothing else', () => {
    const s = live();
    const r = reduce(s, { v: 0, type: 'future_thing', seq: 11, ts, data: {} } as unknown as StreamMessage);
    assert.strictEqual(r.resync, null);
    assert.strictEqual(r.state.seq, 11);
    assert.strictEqual(r.state.trials, s.trials);
  });
});

describe('stream reducer: deltas', () => {
  test('mark appends a day to equity and benchmark', () => {
    const r = reduce(live(), msg('mark', 11, { trial_id: 'hourly_5x', date: '2026-12-08', equity: 10300, benchmark: 8000 }));
    const t = trial(r.state, 'hourly_5x');
    assert.deepStrictEqual(t.equity.at(-1), ['2026-12-08', 10300]);
    assert.deepStrictEqual(t.benchmark!.equity.at(-1), ['2026-12-08', 8000]);
    assert.strictEqual(t.equity.length, 7);
    // other trials are the same objects
    assert.strictEqual(trial(r.state, 'trend_1d'), trend);
  });

  test('mark for an existing date replaces it', () => {
    const r = reduce(live(), msg('mark', 11, { trial_id: 'hourly_5x', date: '2026-12-07', equity: 1, benchmark: null }));
    const t = trial(r.state, 'hourly_5x');
    assert.strictEqual(t.equity.length, 6);
    assert.deepStrictEqual(t.equity.at(-1), ['2026-12-07', 1]);
    assert.deepStrictEqual(t.benchmark!.equity.at(-1), ['2026-12-07', 7922.53]);
  });

  test('mark for an unknown trial is ignored', () => {
    const r = reduce(live(), msg('mark', 11, { trial_id: 'nope', date: 'x', equity: 1, benchmark: null }));
    assert.strictEqual(r.state.seq, 11);
    assert.strictEqual(r.state.trials.length, 3);
  });

  test('trade that opens adds an open position; closing removes it', () => {
    const open: Trade = {
      trial_id: 'trend_1d', index: 0, symbol: 'BTCUSDT', entry_time: ts, exit_time: null,
      side: 'long', entry_price: 1, exit_price: null, notional: 10, fee: 0.1, pnl: null,
    };
    let s = reduce(live(), msg('trade', 11, { trial_id: 'trend_1d', trade: open })).state;
    assert.deepStrictEqual(trial(s, 'trend_1d').open_positions, [open]);
    assert.strictEqual(trial(s, 'trend_1d').trade_count, 1);

    const closed = { ...open, exit_time: ts, exit_price: 2, pnl: 9 };
    s = reduce(s, msg('trade', 12, { trial_id: 'trend_1d', trade: closed })).state;
    assert.deepStrictEqual(trial(s, 'trend_1d').open_positions, []);
    assert.strictEqual(trial(s, 'trend_1d').trade_count, 1);
  });

  test('trial replaces the trial with the same id, or adds a new one', () => {
    const w = waiting(hourly);
    let s = reduce(live(), msg('trial', 11, w)).state;
    assert.strictEqual(trial(s, 'hourly_5x'), w);
    assert.deepStrictEqual(s.trials.map((t) => t.id), ['carry_btc_eth', 'hourly_5x', 'trend_1d']);
    s = reduce(s, msg('trial', 12, { ...trend, id: 'new' })).state;
    assert.strictEqual(s.trials.length, 4);
  });

  test('event is appended; a duplicate seq is not', () => {
    const e: Event = { seq: 11, ts, kind: 'halted', trial_id: null, message: 'stop' };
    let s = reduce(live(), msg('event', 11, e)).state;
    assert.deepStrictEqual(s.events.at(-1), e);
    const n = s.events.length;
    s = reduce(s, msg('event', 12, e)).state;
    assert.strictEqual(s.events.length, n);
  });

  test('price is stored by symbol', () => {
    const s = reduce(live(), msg('price', 11, { symbol: 'ETHUSDT', t: ts, close: 1431.96 })).state;
    assert.deepStrictEqual(s.prices.ETHUSDT, { symbol: 'ETHUSDT', t: ts, close: 1431.96 });
  });

  test('status replaces the status', () => {
    const next = { ...status, feed: 'down' as const };
    const s = reduce(live(), msg('status', 11, next)).state;
    assert.deepStrictEqual(s.status, next);
  });
});
