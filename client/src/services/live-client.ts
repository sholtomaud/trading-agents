/**
 * The `/ws/live` connection: every price and the live-marked fund, about once a second. Each
 * message is complete, so the store holds only the newest one and there is nothing to resync. A
 * drop, or 45 s of silence, clears it (the page then says so rather than showing old prices as
 * live) and reconnects with the same backoff as `/ws`. `/ws/markets` works the same way with its own message.
 */
import type { LiveMessage } from '../../../contract/types.ts';
import { Store } from '../core/store.ts';
import { backoffDelay, type SocketConstructor, type SocketLike, type Timers } from './stream-client.ts';

export interface LiveState<M = LiveMessage> {
  /** The newest message, or null while disconnected. */
  message: M | null;
}

export const createLiveStore = <M = LiveMessage>() => new Store<LiveState<M>>({ message: null });

export const STALE_AFTER_MS = 45_000;

export interface LiveClientOptions<M = LiveMessage> {
  url: string;
  store: Store<LiveState<M>>;
  WebSocket?: SocketConstructor;
  timers?: Timers;
}

export class LiveClient<M = LiveMessage> {
  private readonly url: string;
  private readonly store: Store<LiveState<M>>;
  private readonly Socket: SocketConstructor;
  private readonly timers: Timers;
  private socket: SocketLike | null = null;
  /** The one pending timer: the silence limit while connected, the retry while not. */
  private timer: unknown = null;
  private failures = 0;

  constructor(options: LiveClientOptions<M>) {
    this.url = options.url;
    this.store = options.store;
    this.Socket = options.WebSocket ?? (globalThis.WebSocket as unknown as SocketConstructor);
    this.timers = options.timers ?? {
      setTimeout: (fn, ms) => globalThis.setTimeout(fn, ms),
      clearTimeout: (id) => globalThis.clearTimeout(id as ReturnType<typeof setTimeout>),
    };
  }

  start(): void {
    if (this.socket || this.timer !== null) return;
    this.connect();
  }

  stop(): void {
    this.schedule(null);
    this.detach();
  }

  private connect(): void {
    let socket: SocketLike;
    try {
      socket = new this.Socket(this.url);
    } catch {
      this.fail();
      return;
    }
    this.socket = socket;
    this.schedule(() => this.fail(), STALE_AFTER_MS);
    socket.onmessage = (ev) => {
      if (this.socket === socket) this.receive(ev.data);
    };
    socket.onclose = () => {
      if (this.socket === socket) this.fail();
    };
    socket.onerror = () => {
      if (this.socket === socket) socket.close();
    };
  }

  private receive(raw: unknown): void {
    let message: M;
    try {
      message = JSON.parse(String(raw)) as M;
    } catch {
      return;
    }
    this.failures = 0;
    this.schedule(() => this.fail(), STALE_AFTER_MS);
    this.store.setState({ message });
  }

  private fail(): void {
    this.detach();
    this.schedule(() => this.connect(), backoffDelay(this.failures++));
    if (this.store.getState().message !== null) this.store.setState({ message: null });
  }

  private schedule(fn: (() => void) | null, ms = 0): void {
    if (this.timer !== null) this.timers.clearTimeout(this.timer);
    this.timer = fn
      ? this.timers.setTimeout(() => {
          this.timer = null;
          fn();
        }, ms)
      : null;
  }

  private detach(): void {
    const socket = this.socket;
    this.socket = null;
    socket?.close();
  }
}
