/**
 * The read-only REST endpoints the pages use (docs/schema-v0.md). Paths resolve against the
 * page's base URL; `fetch` is injectable so this runs under `node --test`.
 */
import type { Candidate, Event, FloorSnapshot, Trade } from '../../../contract/types.ts';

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
}
