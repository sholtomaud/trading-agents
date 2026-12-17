/**
 * The read-only REST endpoints the pages use (docs/schema-v0.md). Paths resolve against the
 * page's base URL; `fetch` is injectable so this runs under `node --test`.
 */
import type {
  Candidate,
  Event,
  FloorDetail,
  FloorSnapshot,
  FloorSummary,
  Fund,
  LabAgentDetail,
  LabAgentPage,
  LabGraduate,
  LabRooms,
  Leaderboard,
  Strategy,
  Ticker,
  Trade,
  Trader,
  TuningState,
} from '../../../contract/types.ts';

/**
 * A strategy-pool request's outcome. `starting`: the server answered 503 (the pool is not built
 * yet); `missing`: 404; `offline`: no answer or any other failure.
 */
export type Loaded<T> = { state: 'ok'; data: T } | { state: 'starting' } | { state: 'missing' } | { state: 'offline' };

export interface StrategyFilter {
  floor?: string;
  status?: string;
}

/** `?floor=…&status=…` with only the filters that are set; `''` for none. */
export function strategiesQuery({ floor, status }: StrategyFilter): string {
  const q = new URLSearchParams();
  if (floor) q.set('floor', floor);
  if (status) q.set('status', status);
  const s = q.toString();
  return s ? `?${s}` : '';
}

interface ResponseLike {
  ok: boolean;
  status: number;
  json(): Promise<unknown>;
}
export type FetchLike = (url: string) => Promise<ResponseLike>;

export class Api {
  private readonly base: string;
  private readonly fetch: FetchLike;

  constructor(baseURI: string, fetchImpl: FetchLike = (url) => globalThis.fetch(url)) {
    this.base = baseURI;
    this.fetch = fetchImpl;
  }

  /** The JSON body, null for a 404, and an error for any other failure. */
  private async get<T>(path: string): Promise<T | null> {
    const res = await this.fetch(new URL(path, this.base).href);
    if (res.status === 404) return null;
    if (!res.ok) throw new Error(`GET ${path} failed: HTTP ${res.status}`);
    return (await res.json()) as T;
  }

  /** Newest first; `beforeSeq` pages back. */
  async events({ limit = 50, beforeSeq }: { limit?: number; beforeSeq?: number } = {}): Promise<Event[]> {
    const q = new URLSearchParams({ limit: String(limit) });
    if (beforeSeq !== undefined) q.set('before_seq', String(beforeSeq));
    return (await this.get<Event[]>(`api/events?${q}`)) ?? [];
  }

  /** Open and closed trades, or null for an unknown trial. */
  trades(trialId: string): Promise<Trade[] | null> {
    return this.get<Trade[]>(`api/trials/${encodeURIComponent(trialId)}/trades`);
  }

  /** The trading floor: agents, intraday exposure, the cash ledger and the risk manager. */
  floor(): Promise<FloorSnapshot | null> {
    return this.get<FloorSnapshot>('api/floor');
  }

  async candidates(): Promise<Candidate[]> {
    return (await this.get<Candidate[]>('api/candidates')) ?? [];
  }

  /** The lab's rooms ({enabled: false} when the lab is off). */
  async labRooms(): Promise<LabRooms> {
    return (await this.get<LabRooms>('api/lab/rooms')) ?? { enabled: false, running: false, rooms: [], windows: null, gate: null, families: [], generation_seconds: 0, agents_per_room: 0 };
  }

  /** A page of trainee agents; `query` is `agentsQuery(...)`. */
  async labAgents(query: string): Promise<LabAgentPage | null> {
    return this.get<LabAgentPage>(`api/lab/agents?${query}`);
  }

  /** One trainee's training view, or null for an unknown agent. */
  labAgent(id: string): Promise<LabAgentDetail | null> {
    return this.get<LabAgentDetail>(`api/lab/agents/${encodeURIComponent(id)}`);
  }

  async labGraduates(): Promise<LabGraduate[]> {
    return (await this.get<LabGraduate[]>('api/lab/graduates')) ?? [];
  }

  /** Like `get`, but says why there is no data instead of throwing. */
  private async load<T>(path: string): Promise<Loaded<T>> {
    try {
      const res = await this.fetch(new URL(path, this.base).href);
      if (res.status === 503) return { state: 'starting' };
      if (res.status === 404) return { state: 'missing' };
      if (!res.ok) return { state: 'offline' };
      return { state: 'ok', data: (await res.json()) as T };
    } catch {
      return { state: 'offline' };
    }
  }

  /** Every floor side by side, ranked on forward paper results. */
  fund(): Promise<Loaded<Fund>> {
    return this.load<Fund>('api/fund');
  }

  floors(): Promise<Loaded<FloorSummary[]>> {
    return this.load<FloorSummary[]>('api/floors');
  }

  floorDetail(id: string): Promise<Loaded<FloorDetail>> {
    return this.load<FloorDetail>(`api/floors/${encodeURIComponent(id)}`);
  }

  strategies(filter: StrategyFilter = {}): Promise<Loaded<Leaderboard>> {
    return this.load<Leaderboard>(`api/strategies${strategiesQuery(filter)}`);
  }

  strategy(id: string): Promise<Loaded<Strategy>> {
    return this.load<Strategy>(`api/strategies/${encodeURIComponent(id)}`);
  }

  trader(id: string): Promise<Loaded<Trader>> {
    return this.load<Trader>(`api/traders/${encodeURIComponent(id)}`);
  }

  tuning(): Promise<Loaded<TuningState>> {
    return this.load<TuningState>('api/lab/tuning');
  }

  /** The header ticker's symbols and latest prices (display only). */
  ticker(): Promise<Loaded<Ticker>> {
    return this.load<Ticker>('api/ticker');
  }
}
