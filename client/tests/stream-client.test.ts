import { test, describe, beforeEach } from 'node:test';
import assert from 'node:assert';
import type { StreamMessage } from '../../contract/types.ts';
import {
  StreamClient,
  backoffDelay,
  createAppStore,
  streamUrl,
  type SocketLike,
} from '../src/services/stream-client.ts';
import { hourly, trend } from './fixtures/paper-trials.ts';

// A WebSocket stand-in: tests drive it with open(), send() and drop().
class FakeSocket implements SocketLike {
  static all: FakeSocket[] = [];
  onopen: ((ev: unknown) => void) | null = null;
  onmessage: ((ev: { data: unknown }) => void) | null = null;
  onclose: ((ev: unknown) => void) | null = null;
  onerror: ((ev: unknown) => void) | null = null;
  closed = false;
  url: string;
  constructor(url: string) {
    this.url = url;
    FakeSocket.all.push(this);
  }
  close() {
    if (this.closed) return;
    this.closed = true;
    this.onclose?.({});
  }
  open() {
    this.onopen?.({});
  }
  send(m: unknown) {
    this.onmessage?.({ data: typeof m === 'string' ? m : JSON.stringify(m) });
  }
  /** The server goes away: error then close, as browsers report it. */
  drop() {
    this.onerror?.({});
    this.close();
  }
}

// Timers that only fire when the test advances them.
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
  /** Delays of the timers still waiting, soonest first. */
  get delays() {
    return [...this.pending.values()].map((t) => t.at - this.now).sort((a, b) => a - b);
  }
  advance(ms: number) {
    const end = this.now + ms;
    for (;;) {
      const due = [...this.pending.entries()].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
      if (!due) break;
      this.pending.delete(due[0]);
      this.now = due[1].at;
      due[1].fn();
    }
    this.now = end;
  }
}

const ts = '2026-12-16T00:00:00Z';
const status = { version: '0', mode: 'paper', started_at: ts, data_as_of: null, feed: 'ok', next_refresh_at: null };
const snapshot = (seq: number, server_id = 'a', trials = [hourly, trend]) =>
  ({ v: 0, type: 'snapshot', seq, ts, data: { server_id, status, trials, events: [] } }) as StreamMessage;
const heartbeat = (seq: number) => ({ v: 0, type: 'heartbeat', seq, ts, data: {} });

let timers: FakeTimers;
let client: StreamClient;
const sockets = () => FakeSocket.all;
const last = () => FakeSocket.all.at(-1)!;

beforeEach(() => {
  FakeSocket.all = [];
  timers = new FakeTimers();
  client = new StreamClient({
    url: 'ws://example.test/ws',
    store: createAppStore(),
    WebSocket: FakeSocket,
    timers,
  });
});

describe('backoffDelay', () => {
  test('1 s, 2 s, 4 s ... capped at 30 s', () => {
    assert.deepStrictEqual(
      [0, 1, 2, 3, 4, 5, 6, 20].map(backoffDelay),
      [1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000]
    );
  });
});

describe('streamUrl', () => {
  test('same origin, ws or wss, under the page base', () => {
    assert.strictEqual(streamUrl('http://127.0.0.1:8000/'), 'ws://127.0.0.1:8000/ws');
    assert.strictEqual(streamUrl('https://example.com/app/'), 'wss://example.com/app/ws');
    assert.strictEqual(streamUrl('http://h/app/index.html'), 'ws://h/app/ws');
  });
});

describe('StreamClient', () => {
  test('starts connecting, goes live on the snapshot', () => {
    client.start();
    assert.strictEqual(sockets().length, 1);
    assert.strictEqual(last().url, 'ws://example.test/ws');
    assert.strictEqual(client.store.getState().connection, 'connecting');
    last().open();
    assert.strictEqual(client.store.getState().connection, 'connecting');
    last().send(snapshot(5));
    const s = client.store.getState();
    assert.strictEqual(s.connection, 'live');
    assert.strictEqual(s.serverId, 'a');
    assert.strictEqual(s.trials.length, 2);
  });

  test('applies deltas into the store', () => {
    client.start();
    last().send(snapshot(5));
    last().send({ v: 0, type: 'price', seq: 6, ts, data: { symbol: 'BTCUSDT', t: ts, close: 48000 } });
    assert.strictEqual(client.store.getState().prices.BTCUSDT.close, 48000);
    assert.strictEqual(client.store.getState().seq, 6);
  });

  test('reconnects with backoff 1, 2, 4 ... 30 s while the server is down', () => {
    client.start();
    const seen: number[] = [];
    for (let i = 0; i < 8; i++) {
      last().drop();
      assert.strictEqual(client.store.getState().connection, 'offline');
      seen.push(timers.delays[0]);
      assert.strictEqual(client.store.getState().retryInMs, timers.delays[0]);
      const before = sockets().length;
      timers.advance(timers.delays[0] - 1);
      assert.strictEqual(sockets().length, before, 'no reconnect before the delay');
      timers.advance(1);
      assert.strictEqual(sockets().length, before + 1);
    }
    assert.deepStrictEqual(seen, [1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000]);
  });

  test('stays offline (not connecting) while retrying after a failure', () => {
    client.start();
    last().drop();
    timers.advance(1000);
    assert.strictEqual(client.store.getState().connection, 'offline');
  });

  test('a snapshot resets the backoff', () => {
    client.start();
    last().drop();
    timers.advance(1000);
    last().drop();
    timers.advance(2000);
    last().send(snapshot(1));
    last().drop();
    assert.deepStrictEqual(timers.delays, [1000]);
  });

  test('opening without a snapshot does not reset the backoff', () => {
    client.start();
    last().drop();
    timers.advance(1000);
    last().open();
    last().drop();
    assert.deepStrictEqual(timers.delays, [2000]);
  });

  test('a dropped connection keeps the last data on screen, marked offline', () => {
    client.start();
    last().send(snapshot(5));
    last().drop();
    const s = client.store.getState();
    assert.strictEqual(s.connection, 'offline');
    assert.strictEqual(s.trials.length, 2);
  });

  test('a seq gap drops state, closes the socket and reconnects for a fresh snapshot', () => {
    client.start();
    last().send(snapshot(5));
    const first = last();
    first.send(heartbeat(6));
    first.send(heartbeat(8));
    assert.strictEqual(first.closed, true);
    const s = client.store.getState();
    assert.strictEqual(s.connection, 'connecting');
    assert.deepStrictEqual(s.trials, []);
    assert.strictEqual(s.serverId, null);
    assert.strictEqual(s.seq, null);
    assert.deepStrictEqual(timers.delays.slice(0, 1), [1000]);
    timers.advance(1000);
    assert.strictEqual(sockets().length, 2);
    last().send(snapshot(40));
    assert.strictEqual(client.store.getState().connection, 'live');
    assert.strictEqual(client.store.getState().trials.length, 2);
  });

  test('messages from a socket that was replaced are ignored', () => {
    client.start();
    last().send(snapshot(5));
    const first = last();
    first.send(heartbeat(9)); // gap -> resync
    timers.advance(1000);
    last().send(snapshot(1, 'a', [trend]));
    first.send(snapshot(50, 'old', [hourly]));
    assert.deepStrictEqual(client.store.getState().trials.map((t) => t.id), ['trend_1d']);
  });

  test('a delta before the snapshot resyncs', () => {
    client.start();
    last().send(heartbeat(3));
    assert.strictEqual(last().closed, true);
    assert.strictEqual(client.store.getState().connection, 'connecting');
  });

  test('a new server id on reconnect replaces the state without another reconnect', () => {
    client.start();
    last().send(snapshot(5, 'a', [hourly, trend]));
    last().drop();
    timers.advance(1000);
    last().send(snapshot(1, 'b', [trend]));
    const s = client.store.getState();
    assert.strictEqual(s.serverId, 'b');
    assert.deepStrictEqual(s.trials.map((t) => t.id), ['trend_1d']);
    assert.strictEqual(s.connection, 'live');
    assert.strictEqual(sockets().length, 2);
  });

  test('unparseable messages force a resync', () => {
    client.start();
    last().send(snapshot(5));
    last().send('not json');
    assert.strictEqual(sockets()[0].closed, true);
    assert.strictEqual(client.store.getState().connection, 'connecting');
  });

  test('silence for longer than the stale limit reconnects', () => {
    client.start();
    last().send(snapshot(5));
    timers.advance(44_999);
    last().send(heartbeat(6));
    timers.advance(44_999);
    assert.strictEqual(sockets()[0].closed, false);
    timers.advance(1);
    assert.strictEqual(sockets()[0].closed, true);
    assert.strictEqual(client.store.getState().connection, 'offline');
  });

  test('stop closes the socket and cancels every timer', () => {
    client.start();
    last().drop();
    client.stop();
    assert.deepStrictEqual(timers.delays, []);
    client.start();
    const s = last();
    client.stop();
    assert.strictEqual(s.closed, true);
    assert.deepStrictEqual(timers.delays, []);
    assert.strictEqual(sockets().length, 2);
  });

  test('a constructor that throws counts as a failed attempt', () => {
    let calls = 0;
    const Throwing = class {
      constructor() {
        calls++;
        throw new Error('blocked');
      }
    } as unknown as typeof FakeSocket;
    const c = new StreamClient({ url: 'ws://x/ws', store: createAppStore(), WebSocket: Throwing, timers });
    c.start();
    assert.strictEqual(c.store.getState().connection, 'offline');
    timers.advance(1000);
    assert.strictEqual(calls, 2);
    c.stop();
  });
});
