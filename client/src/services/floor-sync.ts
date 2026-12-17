/**
 * Keeps the store's trading floor current. The floor comes in the stream's snapshot; when a
 * message changes what it is derived from (the reducer sets `floorStale`), this fetches
 * GET /api/floor again, at most once a second. Prices need no fetch: the page marks positions
 * to the stream's `price` messages itself (floor-view.ts).
 */
import type { FloorSnapshot } from '../../../contract/types.ts';
import type { Store } from '../core/store.ts';
import type { AppState, Timers } from './stream-client.ts';

export const FLOOR_MIN_INTERVAL_MS = 1000;

export interface FloorSyncOptions {
  store: Store<AppState>;
  fetchFloor: () => Promise<FloorSnapshot | null>;
  timers?: Timers;
  now?: () => number;
}

const defaultTimers: Timers = {
  setTimeout: (fn, ms) => globalThis.setTimeout(fn, ms),
  clearTimeout: (id) => globalThis.clearTimeout(id as ReturnType<typeof setTimeout>),
};

export class FloorSync {
  private readonly store: Store<AppState>;
  private readonly fetchFloor: () => Promise<FloorSnapshot | null>;
  private readonly timers: Timers;
  private readonly now: () => number;
  private inFlight = false;
  private timer: unknown = null;
  private last = -Infinity;
  private readonly onChange = () => this.check();

  constructor(options: FloorSyncOptions) {
    this.store = options.store;
    this.fetchFloor = options.fetchFloor;
    this.timers = options.timers ?? defaultTimers;
    this.now = options.now ?? (() => Date.now());
  }

  start(): void {
    this.store.addEventListener('change', this.onChange);
    this.check();
  }

  stop(): void {
    this.store.removeEventListener('change', this.onChange);
    if (this.timer !== null) this.timers.clearTimeout(this.timer);
    this.timer = null;
  }

  private check(): void {
    if (!this.store.getState().floorStale || this.inFlight || this.timer !== null) return;
    const wait = this.last + FLOOR_MIN_INTERVAL_MS - this.now();
    if (wait > 0) {
      this.timer = this.timers.setTimeout(() => {
        this.timer = null;
        this.check();
      }, wait);
      return;
    }
    void this.fetch();
  }

  private async fetch(): Promise<void> {
    this.inFlight = true;
    this.last = this.now();
    this.store.setState({ floorStale: false });
    try {
      const floor = await this.fetchFloor();
      if (floor) this.store.setState({ floor });
    } catch {
      this.store.setState({ floorStale: true }); // retried once the second has passed
    } finally {
      this.inFlight = false;
    }
    this.check();
  }
}
