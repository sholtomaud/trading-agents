/**
 * The `/ws` connection: applies stream messages to a Store through the reducer, resyncs from a
 * fresh snapshot on a seq gap, and reconnects with backoff (1 s, 2 s, 4 s ... capped at 30 s).
 * The WebSocket constructor and timers are injectable so it runs under `node --test`.
 */
import type { StreamMessage } from '../../../contract/types.ts';
import { Store } from '../core/store.ts';
import { initialStreamState, reduce, type StreamState } from './stream-reducer.ts';

/**
 * `connecting`: the first attempt, or a resync, before its snapshot.
 * `live`: a snapshot has arrived on the open socket.
 * `offline`: the last attempt failed or dropped; retrying after `retryInMs`.
 */
export type Connection = 'connecting' | 'live' | 'offline';

export interface AppState extends StreamState {
  connection: Connection;
  /** Delay before the scheduled reconnect while offline, else null. */
  retryInMs: number | null;
}

/** The part of the browser WebSocket the client uses. */
export interface SocketLike {
  onopen: ((ev: never) => void) | null;
  onmessage: ((ev: { data: unknown }) => void) | null;
  onclose: ((ev: never) => void) | null;
  onerror: ((ev: never) => void) | null;
  close(code?: number, reason?: string): void;
}
export type SocketConstructor = new (url: string) => SocketLike;

export interface Timers {
  setTimeout(fn: () => void, ms: number): unknown;
  clearTimeout(id: unknown): void;
}

export interface StreamClientOptions {
  url: string;
  store: Store<AppState>;
  WebSocket?: SocketConstructor;
  timers?: Timers;
  /** Reconnect when nothing (not even a heartbeat) arrives for this long. Default 45 s, three heartbeats. */
  staleAfterMs?: number;
}

export const BACKOFF_BASE_MS = 1000;
export const BACKOFF_CAP_MS = 30_000;

/** Delay before reconnect attempt `n` (0-based): 1 s, 2 s, 4 s ... capped at 30 s. */
export function backoffDelay(attempt: number): number {
  return Math.min(BACKOFF_BASE_MS * 2 ** Math.min(attempt, 16), BACKOFF_CAP_MS);
}

/** The stream URL for a page: same origin, `ws:` or `wss:`, under the page's `<base href>`. */
export function streamUrl(baseURI: string): string {
  const url = new URL('ws', baseURI);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  return url.href;
}

export function initialAppState(): AppState {
  return { ...initialStreamState(), connection: 'connecting', retryInMs: null };
}

export function createAppStore(): Store<AppState> {
  return new Store<AppState>(initialAppState());
}

const defaultTimers: Timers = {
  setTimeout: (fn, ms) => globalThis.setTimeout(fn, ms),
  clearTimeout: (id) => globalThis.clearTimeout(id as ReturnType<typeof setTimeout>),
};

export class StreamClient {
  readonly store: Store<AppState>;
  private readonly url: string;
  private readonly Socket: SocketConstructor;
  private readonly timers: Timers;
  private readonly staleAfterMs: number;

  private socket: SocketLike | null = null;
  private retryTimer: unknown = null;
  private staleTimer: unknown = null;
  /** Consecutive attempts that ended without a snapshot. */
  private failures = 0;
  private running = false;

  constructor(options: StreamClientOptions) {
    this.url = options.url;
    this.store = options.store;
    this.Socket = options.WebSocket ?? (globalThis.WebSocket as unknown as SocketConstructor);
    this.timers = options.timers ?? defaultTimers;
    this.staleAfterMs = options.staleAfterMs ?? 45_000;
  }

  /** Opens the connection. Does nothing if already started. */
  start(): void {
    if (this.running) return;
    this.running = true;
    this.store.setState({ connection: 'connecting', retryInMs: null });
    this.connect();
  }

  /** Closes the connection and cancels any reconnect. State is kept. */
  stop(): void {
    this.running = false;
    this.clearTimers();
    this.detach();
  }

  private connect(): void {
    this.retryTimer = null;
    let socket: SocketLike;
    try {
      socket = new this.Socket(this.url);
    } catch {
      this.fail();
      return;
    }
    this.socket = socket;
    socket.onmessage = (ev) => {
      if (this.socket === socket) this.receive(ev.data);
    };
    socket.onclose = () => {
      if (this.socket === socket) this.fail();
    };
    // Browsers follow an error with close; close() is safe to repeat.
    socket.onerror = () => {
      if (this.socket === socket) socket.close();
    };
  }

  private receive(raw: unknown): void {
    let message: StreamMessage;
    try {
      message = JSON.parse(String(raw)) as StreamMessage;
    } catch {
      this.resync();
      return;
    }
    const { state, resync } = reduce(this.store.getState(), message);
    if (resync) {
      this.resync();
      return;
    }
    this.armStaleTimer();
    if (message.type === 'snapshot') {
      this.failures = 0;
      this.store.setState({ ...state, connection: 'live', retryInMs: null });
    } else {
      this.store.setState(state);
    }
  }

  /** Drop the state and reconnect for a fresh snapshot. */
  private resync(): void {
    this.detach();
    this.store.setState({ ...initialStreamState(), connection: 'connecting', retryInMs: null });
    this.schedule();
  }

  /** The attempt failed or the connection dropped: keep the last data, show offline, retry. */
  private fail(): void {
    this.detach();
    const delay = this.schedule();
    this.store.setState({ connection: 'offline', retryInMs: delay });
  }

  private schedule(): number {
    const delay = backoffDelay(this.failures++);
    if (this.running) {
      this.cancel('retryTimer');
      this.retryTimer = this.timers.setTimeout(() => this.connect(), delay);
    }
    return delay;
  }

  private armStaleTimer(): void {
    this.cancel('staleTimer');
    this.staleTimer = this.timers.setTimeout(() => {
      this.staleTimer = null;
      this.fail();
    }, this.staleAfterMs);
  }

  /** Forget the current socket (its late callbacks are ignored) and close it. */
  private detach(): void {
    this.cancel('staleTimer');
    const socket = this.socket;
    this.socket = null;
    socket?.close();
  }

  private cancel(which: 'retryTimer' | 'staleTimer'): void {
    if (this[which] !== null) this.timers.clearTimeout(this[which]);
    this[which] = null;
  }

  private clearTimers(): void {
    this.cancel('retryTimer');
    this.cancel('staleTimer');
  }
}
