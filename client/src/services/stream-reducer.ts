/**
 * The stream protocol as a pure function (docs/schema-v0.md): `reduce(state, message)` returns
 * the next state, and says when the connection must resync from a fresh snapshot.
 */
import type {
  Event,
  FloorSnapshot,
  PriceData,
  Status,
  StreamMessage,
  Trade,
  Trial,
} from '../../../contract/types.ts';

/** Events kept in memory, as many as a snapshot carries. */
export const EVENT_LIMIT = 50;

export interface StreamState {
  /** From the last snapshot; null until one arrives. */
  serverId: string | null;
  /** Seq of the last message applied; null until a snapshot arrives. */
  seq: number | null;
  status: Status | null;
  trials: Trial[];
  /** Oldest first, at most {@link EVENT_LIMIT}. */
  events: Event[];
  /** Latest `price` message per symbol (`BTCUSDT`, `ETHUSDT`). */
  prices: Record<string, PriceData>;
  /** When each symbol's latest price arrived: its envelope `ts`. */
  priceAt: Record<string, string>;
  /** The trading floor from the snapshot or GET /api/floor; null from a server without one. */
  floor: FloorSnapshot | null;
  /** Something the floor is derived from changed since it was fetched: fetch it again. */
  floorStale: boolean;
}

/**
 * Why the connection must be dropped and reopened for a fresh snapshot:
 * `gap` (a seq was skipped) or `no_snapshot` (a delta arrived before the snapshot).
 */
export type ResyncReason = 'gap' | 'no_snapshot';

export interface ReduceResult {
  state: StreamState;
  /** Non-null: drop the state and reconnect. `state` is then the unchanged input. */
  resync: ResyncReason | null;
  /** A snapshot came from a different server process than the state it replaced. */
  serverChanged: boolean;
}

export function initialStreamState(): StreamState {
  return {
    serverId: null,
    seq: null,
    status: null,
    trials: [],
    events: [],
    prices: {},
    priceAt: {},
    floor: null,
    floorStale: false,
  };
}

const result = (state: StreamState, resync: ResyncReason | null = null, serverChanged = false): ReduceResult => ({
  state,
  resync,
  serverChanged,
});

function withEvents(events: Event[], added: Event[]): Event[] {
  const bySeq = new Map(events.map((e) => [e.seq, e]));
  for (const e of added) if (!bySeq.has(e.seq)) bySeq.set(e.seq, e);
  return [...bySeq.values()].sort((a, b) => a.seq - b.seq).slice(-EVENT_LIMIT);
}

function updateTrial(trials: Trial[], id: string, update: (t: Trial) => Trial): Trial[] {
  return trials.map((t) => (t.id === id ? update(t) : t));
}

function upsertPoint(series: [string, number][], date: string, value: number): [string, number][] {
  const i = series.findIndex(([d]) => d === date);
  if (i === -1) return [...series, [date, value]];
  const next = series.slice();
  next[i] = [date, value];
  return next;
}

function applyTrade(t: Trial, trade: Trade): Trial {
  const others = t.open_positions.filter((p) => p.index !== trade.index);
  const open = trade.exit_time === null ? [...others, trade].sort((a, b) => a.index - b.index) : others;
  return { ...t, open_positions: open, trade_count: Math.max(t.trade_count, trade.index + 1) };
}

export function reduce(state: StreamState, message: StreamMessage): ReduceResult {
  if (message.type === 'snapshot') {
    const { server_id, status, trials, events } = message.data;
    const serverChanged = state.serverId !== null && state.serverId !== server_id;
    return result(
      {
        serverId: server_id,
        seq: message.seq,
        status,
        trials: trials.slice(),
        events: withEvents([], events),
        prices: serverChanged ? {} : state.prices,
        priceAt: serverChanged ? {} : state.priceAt,
        floor: message.data.floor ?? null,
        floorStale: false,
      },
      null,
      serverChanged
    );
  }

  if (state.seq === null) return result(state, 'no_snapshot');
  if (message.seq <= state.seq) return result(state);
  if (message.seq !== state.seq + 1) return result(state, 'gap');

  const next: StreamState = { ...state, seq: message.seq };
  switch (message.type) {
    case 'mark': {
      const { trial_id, date, equity, benchmark } = message.data;
      next.trials = updateTrial(state.trials, trial_id, (t) => ({
        ...t,
        equity: upsertPoint(t.equity, date, equity),
        benchmark:
          t.benchmark && benchmark !== null
            ? { ...t.benchmark, equity: upsertPoint(t.benchmark.equity, date, benchmark) }
            : t.benchmark,
      }));
      next.floorStale = true;
      break;
    }
    case 'trade':
      next.trials = updateTrial(state.trials, message.data.trial_id, (t) => applyTrade(t, message.data.trade));
      next.floorStale = true;
      break;
    case 'trial': {
      const trial = message.data;
      next.trials = state.trials.some((t) => t.id === trial.id)
        ? updateTrial(state.trials, trial.id, () => trial)
        : [...state.trials, trial];
      next.floorStale = true;
      break;
    }
    case 'event':
      next.events = withEvents(state.events, [message.data]);
      if (message.data.kind === 'risk_breach' || message.data.kind === 'risk_cleared') next.floorStale = true;
      break;
    case 'price':
      next.prices = { ...state.prices, [message.data.symbol]: message.data };
      next.priceAt = { ...state.priceAt, [message.data.symbol]: message.ts };
      break;
    case 'status':
      next.status = message.data;
      next.floorStale = true;
      break;
    default:
      // heartbeat, and types newer than this client: only the seq moves.
      break;
  }
  return result(next);
}
