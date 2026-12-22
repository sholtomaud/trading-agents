import { test, describe, beforeEach } from 'node:test';
import assert from 'node:assert';
import type { LiveMessage } from '../../contract/types.ts';
import { LiveClient, createLiveStore } from '../src/services/live-client.ts';
import type { SocketLike } from '../src/services/stream-client.ts';

class FakeSocket implements SocketLike {
  static all: FakeSocket[] = [];
  onopen: ((ev: unknown) => void) | null = null;
  onmessage: ((ev: { data: unknown }) => void) | null = null;
  onclose: ((ev: unknown) => void) | null = null;
  onerror: ((ev: unknown) => void) | null = null;
  url: string;
  closed = false;
  constructor(url: string) {
    this.url = url;
    FakeSocket.all.push(this);
  }
  close() {
    if (this.closed) return;
    this.closed = true;
    this.onclose?.({});
  }
}

let timers: { at: number; fn: () => void; id: number }[] = [];
let ids = 0;
const fake = {
  setTimeout: (fn: () => void, at: number) => (timers.push({ at, fn, id: ++ids }), ids),
  clearTimeout: (id: unknown) => void (timers = timers.filter((t) => t.id !== id)),
};
const fire = (at: number) => {
  const t = timers.find((x) => x.at === at)!;
  timers = timers.filter((x) => x !== t);
  t.fn();
};
const last = () => FakeSocket.all.at(-1)!;
const message = (price: number): LiveMessage => ({
  v: 0, ts: '2026-12-16T09:30:00Z', feed: 'ok', feed_kind: 'binance', simulated: false, live: true, fund: null,
  prices: [{ symbol: 'SOLUSDT', price, open_24h: 100, t: '2026-12-16T09:30:00Z' }],
});

describe('LiveClient', () => {
  beforeEach(() => {
    FakeSocket.all = [];
    timers = [];
  });
  const start = () => {
    const store = createLiveStore();
    const client = new LiveClient({ url: 'ws://x/ws/live', store, WebSocket: FakeSocket, timers: fake });
    client.start();
    return { store, client };
  };

  test('keeps the newest message', () => {
    const { store } = start();
    assert.strictEqual(last().url, 'ws://x/ws/live');
    last().onmessage!({ data: JSON.stringify(message(140)) });
    last().onmessage!({ data: JSON.stringify(message(141)) });
    assert.strictEqual(store.getState().message!.prices[0].price, 141);
  });

  test('a drop clears the prices and reconnects with backoff, reset by a message', () => {
    const { store } = start();
    last().onmessage!({ data: JSON.stringify(message(140)) });
    last().close();
    assert.strictEqual(store.getState().message, null);
    fire(1000);
    assert.strictEqual(FakeSocket.all.length, 2);
    last().close();
    fire(2000);
    last().onmessage!({ data: JSON.stringify(message(142)) });
    assert.strictEqual(store.getState().message!.prices[0].price, 142);
    last().close();
    assert.ok(timers.some((t) => t.at === 1000));
  });

  test('silence for 45 s counts as a drop', () => {
    const { store } = start();
    last().onmessage!({ data: JSON.stringify(message(140)) });
    fire(45_000);
    assert.strictEqual(store.getState().message, null);
    assert.ok(FakeSocket.all[0].closed);
    fire(1000);
    assert.strictEqual(FakeSocket.all.length, 2);
  });

  test('a socket that never answers is given up on', () => {
    start();
    fire(45_000);
    assert.ok(FakeSocket.all[0].closed);
  });

  test('text that is not JSON is ignored; stop closes and does not reconnect', () => {
    const { store, client } = start();
    last().onmessage!({ data: 'x' });
    assert.strictEqual(store.getState().message, null);
    client.stop();
    assert.ok(last().closed);
    assert.deepStrictEqual(timers, []);
  });
});
