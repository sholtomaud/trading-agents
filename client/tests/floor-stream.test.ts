import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { FloorSnapshot, StreamMessage } from '../../contract/types.ts';
import { initialStreamState, reduce, type StreamState } from '../src/services/stream-reducer.ts';
import { createAppStore, type AppState } from '../src/services/stream-client.ts';
import { FloorSync } from '../src/services/floor-sync.ts';
import { Store } from '../src/core/store.ts';
import { goldenFloor } from './fixtures/floor-golden.ts';
import { carry } from './fixtures/paper-trials.ts';

const ts = '2026-12-16T09:30:00Z';
const status = {
  version: '0.1.0',
  mode: 'paper',
  started_at: ts,
  data_as_of: '2026-12-15',
  feed: 'ok',
  next_refresh_at: null,
} as const;

const snapshot = (seq: number, floor?: FloorSnapshot | null): StreamMessage => ({
  v: 0,
  type: 'snapshot',
  seq,
  ts,
  data: { server_id: 'a', status, trials: [carry], events: [], ...(floor === undefined ? {} : { floor }) },
});
const msg = (type: StreamMessage['type'], seq: number, data: unknown, at = ts) =>
  ({ v: 0, type, seq, ts: at, data }) as StreamMessage;

function live(): StreamState {
  return reduce(initialStreamState(), snapshot(10, goldenFloor)).state;
}

describe('stream reducer: the trading floor', () => {
  test('starts with no floor and no price times', () => {
    const s = initialStreamState();
    assert.strictEqual(s.floor, null);
    assert.strictEqual(s.floorStale, false);
    assert.deepStrictEqual(s.priceAt, {});
  });

  test('a snapshot carries the floor; an older server sends none', () => {
    const s = live();
    assert.strictEqual(s.floor, goldenFloor);
    assert.strictEqual(s.floorStale, false);
    assert.strictEqual(reduce(initialStreamState(), snapshot(10)).state.floor, null);
  });

  test('a price records when it arrived, from its envelope', () => {
    const s = reduce(live(), msg('price', 11, { symbol: 'BTCUSDT', t: '2026-12-16T09:29:00Z', close: 1 }, '2026-12-16T09:29:42Z'))
      .state;
    assert.deepStrictEqual(s.priceAt, { BTCUSDT: '2026-12-16T09:29:42Z' });
    assert.strictEqual(s.floorStale, false);
  });

  test('marks, trades, trials, status and risk events make the floor stale', () => {
    const cases: [StreamMessage['type'], unknown][] = [
      ['mark', { trial_id: 'carry_btc_eth', date: '2026-12-16', equity: 1, benchmark: null }],
      ['trade', { trial_id: 'carry_btc_eth', trade: carry.open_positions[0] }],
      ['trial', carry],
      ['status', status],
      ['event', { seq: 11, ts, kind: 'risk_breach', trial_id: null, message: 'x' }],
      ['event', { seq: 11, ts, kind: 'risk_cleared', trial_id: null, message: 'x' }],
    ];
    for (const [type, data] of cases) {
      assert.strictEqual(reduce(live(), msg(type, 11, data)).state.floorStale, true, type);
    }
    assert.strictEqual(reduce(live(), msg('heartbeat', 11, {})).state.floorStale, false);
    assert.strictEqual(
      reduce(live(), msg('event', 11, { seq: 11, ts, kind: 'day_closed', trial_id: null, message: 'x' })).state.floorStale,
      false
    );
  });
});

class FakeTimers {
  now = 0;
  private next = 1;
  pending = new Map<number, { at: number; fn: () => void }>();
  setTimeout = (fn: () => void, ms: number) => {
    const id = this.next++;
    this.pending.set(id, { at: this.now + ms, fn });
    return id;
  };
  clearTimeout = (id: unknown) => {
    this.pending.delete(id as number);
  };
  advance(ms: number) {
    this.now += ms;
    for (const [id, t] of [...this.pending]) {
      if (t.at <= this.now) {
        this.pending.delete(id);
        t.fn();
      }
    }
  }
}

const flush = () => new Promise((r) => setImmediate(r));

describe('floor sync', () => {
  function setup(result: () => Promise<FloorSnapshot>) {
    const store: Store<AppState> = createAppStore();
    const timers = new FakeTimers();
    let calls = 0;
    const sync = new FloorSync({
      store,
      fetchFloor: () => {
        calls++;
        return result();
      },
      timers,
      now: () => timers.now,
    });
    sync.start();
    return { store, timers, sync, calls: () => calls };
  }

  test('fetches the floor when it goes stale, at most once a second', async () => {
    const fresh = { ...goldenFloor, as_of: 'fresh' };
    const { store, timers, calls } = setup(async () => fresh);
    store.setState({ floorStale: true });
    await flush();
    assert.strictEqual(calls(), 1);
    assert.strictEqual(store.getState().floor, fresh);
    assert.strictEqual(store.getState().floorStale, false);

    store.setState({ floorStale: true });
    await flush();
    assert.strictEqual(calls(), 1); // too soon: waits for the second to pass
    timers.advance(1000);
    await flush();
    assert.strictEqual(calls(), 2);
  });

  test('a failed fetch retries after a second', async () => {
    let fail = true;
    const { store, timers, calls } = setup(async () => {
      if (fail) throw new Error('down');
      return goldenFloor;
    });
    store.setState({ floorStale: true });
    await flush();
    assert.strictEqual(calls(), 1);
    assert.strictEqual(store.getState().floor, null);
    fail = false;
    timers.advance(1000);
    await flush();
    assert.strictEqual(calls(), 2);
    assert.strictEqual(store.getState().floor, goldenFloor);
  });

  test('stop() stops listening', async () => {
    const { store, sync, calls } = setup(async () => goldenFloor);
    sync.stop();
    store.setState({ floorStale: true });
    await flush();
    assert.strictEqual(calls(), 0);
  });
});
