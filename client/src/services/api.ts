/**
 * The read-only REST endpoints the pages use (docs/schema-v0.md). Paths resolve against the
 * page's base URL; `fetch` is injectable so this runs under `node --test`.
 */
import type {
  CapitalFlow,
  CapitalFlowIn,
  Overnight,
  Owner,
  Alert,
  AssistantReply,
  AssistantRequest,
  AssistantStatus,
  Candidate,
  Directive,
  DirectiveIn_Input as DirectiveIn,
  DirectiveState,
  GlossaryEntry,
  Headline,
  RunwayHistory,
  SettingGroup,
  SettingsState,
  FundStart,
  FundStartIn,
  Treasury,
  Desk,
  DeskDetail,
  Event,
  FloorDetail,
  FloorRisk, FloorRiskCalls,
  FloorSnapshot,
  FloorSummary,
  Fund,
  LabAgentDetail,
  LabAgentPage,
  LabCandidateDetail,
  LabCandidatePage,
  LabGraduate,
  LabRooms,
  Leaderboard,
  Strategy,
  Ticker,
  ToolSpec,
  Trade,
  Trader,
  TuningState,
  SimBatchDetail,
  SimPlanIn_Input as SimPlanIn,
  SimReplay,
  Simulations,
  Studies,
  StudyAgent,
  StudyDetail,
  StudyPay,
  StudyPlanIn,
} from '../../../contract/types.ts';

/**
 * A strategy-pool request's outcome. `starting`: the server answered 503 (the pool is not built
 * yet); `missing`: 404; `offline`: no answer or any other failure.
 */
export type Loaded<T> = { state: 'ok'; data: T } | { state: 'starting' } | { state: 'missing' } | { state: 'offline' };

/** A write's outcome: like `Loaded`, plus `invalid` for a 422 with the server's reason. */
export type Sent<T> = Loaded<T> | { state: 'invalid'; message: string };

/** The reason in a 422 body: FastAPI's string `detail`, or pydantic's list of field errors. */
export function validationMessage(body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const parts = detail.map((d: { loc?: unknown[]; msg?: string }) => {
      const loc = (d.loc ?? []).filter((x) => x !== 'body').join('.');
      return loc ? `${loc}: ${d.msg ?? 'invalid'}` : (d.msg ?? 'invalid');
    });
    if (parts.length) return parts.join('; ');
  }
  return 'The server refused the request as invalid.';
}

export interface StrategyFilter {
  floor?: string;
  status?: string;
  /** Paging: the server's default page is the top 100. */
  limit?: number;
  offset?: number;
}

/** `?floor=…&status=…` with only the filters that are set; `''` for none. */
export function strategiesQuery({ floor, status, limit, offset }: StrategyFilter): string {
  const q = new URLSearchParams();
  if (floor) q.set('floor', floor);
  if (status) q.set('status', status);
  if (limit !== undefined) q.set('limit', String(limit));
  if (offset) q.set('offset', String(offset));
  const s = q.toString();
  return s ? `?${s}` : '';
}

interface ResponseLike {
  ok: boolean;
  status: number;
  json(): Promise<unknown>;
}
export interface RequestInitLike {
  method?: string;
  headers?: Record<string, string>;
  body?: string;
}
export type FetchLike = (url: string, init?: RequestInitLike) => Promise<ResponseLike>;

export class Api {
  private readonly base: string;
  private readonly fetch: FetchLike;

  constructor(baseURI: string, fetchImpl: FetchLike = (url, init) => globalThis.fetch(url, init)) {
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

  /** Every configuration the trainees scored, a page at a time (query from candidatesQuery). */
  labCandidates(query: string): Promise<Loaded<LabCandidatePage>> {
    return this.load<LabCandidatePage>(`api/lab/candidates?${query}`);
  }

  /** One candidate: full parameters, every evaluation, its gate verdict and the settings. */
  labCandidate(id: string): Promise<Loaded<LabCandidateDetail>> {
    return this.load<LabCandidateDetail>(`api/lab/candidates/${encodeURIComponent(id)}`);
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

  /** What a floor holds, what that puts at risk and how it is hedged. */
  floorRisk(id: string): Promise<Loaded<FloorRisk>> {
    return this.load<FloorRisk>(`api/floors/${encodeURIComponent(id)}/risk`);
  }

  /** What each of a floor's traders last decided about its risk, and why. */
  floorRiskCalls(id: string): Promise<Loaded<FloorRiskCalls>> {
    return this.load<FloorRiskCalls>(`api/floors/${encodeURIComponent(id)}/risk-calls`);
  }

  strategies(filter: StrategyFilter = {}): Promise<Loaded<Leaderboard>> {
    return this.load<Leaderboard>(`api/strategies${strategiesQuery(filter)}`);
  }

  strategy(id: string): Promise<Loaded<Strategy>> {
    return this.load<Strategy>(`api/strategies/${encodeURIComponent(id)}`);
  }

  /** The strategy on the live desk, or null when the desk is off or does not run it. */
  async deskStrategy(id: string): Promise<DeskDetail | null> {
    const desk = await this.get<Desk>('api/desk/strategies');
    if (!desk?.enabled || !desk.strategies.some((s) => s.id === id)) return null;
    return this.get<DeskDetail>(`api/desk/strategies/${encodeURIComponent(id)}`);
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

  /** POSTs JSON; says why when there is no result, including the reason for a 422. */
  private async send<T>(path: string, body?: unknown): Promise<Sent<T>> {
    try {
      const init: RequestInitLike = { method: 'POST' };
      if (body !== undefined) {
        init.headers = { 'Content-Type': 'application/json' };
        init.body = JSON.stringify(body);
      }
      const res = await this.fetch(new URL(path, this.base).href, init);
      if (res.status === 422) {
        let parsed: unknown = null;
        try {
          parsed = await res.json();
        } catch {
          // no body: the generic message below
        }
        return { state: 'invalid', message: validationMessage(parsed) };
      }
      if (res.status === 503) return { state: 'starting' };
      if (res.status === 404) return { state: 'missing' };
      if (!res.ok) return { state: 'offline' };
      return { state: 'ok', data: (await res.json()) as T };
    } catch {
      return { state: 'offline' };
    }
  }

  /** Can the CEO go to sleep? The verdict, its checks, the worst night and the last 12 hours. */
  overnight(): Promise<Loaded<Overnight>> {
    return this.load<Overnight>('api/overnight');
  }

  /** The owner's money questions, answered now. */
  owner(): Promise<Loaded<Owner>> {
    return this.load<Owner>('api/owner');
  }

  /** Records money the owner puts in (positive) or takes out (negative), from today. */
  addCapital(body: CapitalFlowIn): Promise<Sent<CapitalFlow>> {
    return this.send<CapitalFlow>('api/capital', body);
  }

  /** The CEO's five numbers and the alerts open now. */
  headline(): Promise<Loaded<Headline>> {
    return this.load<Headline>('api/headline');
  }

  /** Costs (real) against trading income (paper), the reserve and the cost ratio. */
  treasury(): Promise<Loaded<Treasury>> {
    return this.load<Treasury>('api/treasury');
  }

  /** The latest runway forecast and how earlier nightly forecasts moved. */
  runway(): Promise<Loaded<RunwayHistory>> {
    return this.load<RunwayHistory>('api/runway');
  }

  alerts({ openOnly = false }: { openOnly?: boolean } = {}): Promise<Loaded<Alert[]>> {
    return this.load<Alert[]>(`api/alerts?open_only=${openOnly}`);
  }

  directives(): Promise<Loaded<DirectiveState>> {
    return this.load<DirectiveState>('api/directives');
  }

  /** Issues a directive; it applies from the next decision point. */
  issueDirective(body: DirectiveIn): Promise<Sent<Directive>> {
    return this.send<Directive>('api/directives', body);
  }

  revokeDirective(id: number): Promise<Sent<Directive>> {
    return this.send<Directive>(`api/directives/${encodeURIComponent(String(id))}/revoke`);
  }

  /** The settings forms: each value in force, a suggested one and its limits. */
  settings(): Promise<Loaded<SettingsState>> {
    return this.load<SettingsState>('api/settings');
  }

  /** What the fund started with, the days it can start again from, and the funds before it. */
  fundStart(): Promise<Loaded<FundStart>> {
    return this.load<FundStart>('api/fund/start');
  }

  /** Starts the fund again with new amounts from a past close. */
  startFund(body: FundStartIn): Promise<Sent<FundStart>> {
    return this.send<FundStart>('api/fund/start', body);
  }

  /** Saves one form; the answer is the form as saved. */
  saveSettings(group: string, values: Record<string, unknown>): Promise<Sent<SettingGroup>> {
    return this.send<SettingGroup>(`api/settings/${encodeURIComponent(group)}`, { values });
  }

  /** Every indicator and measure the app shows, defined once. */
  glossary(): Promise<Loaded<GlossaryEntry[]>> {
    return this.load<GlossaryEntry[]>('api/glossary');
  }

  /** Whether the assistant is on, its model and its budget. */
  assistantStatus(): Promise<Loaded<AssistantStatus>> {
    return this.load<AssistantStatus>('api/assistant');
  }

  /** Asks the assistant about the page; it can only propose directives. */
  ask(body: AssistantRequest): Promise<Sent<AssistantReply>> {
    return this.send<AssistantReply>('api/assistant', body);
  }

  /** The app functions an LLM may call. */
  tools(): Promise<Loaded<ToolSpec[]>> {
    return this.load<ToolSpec[]>('api/tools');
  }

  /** Agents trained once on recorded prices, then thousands of simulated funds: every study, and what a new one would use. */
  studies(): Promise<Loaded<Studies>> {
    return this.load<Studies>('api/studies');
  }

  startStudy(body: StudyPlanIn): Promise<Sent<StudyDetail>> {
    return this.send<StudyDetail>('api/studies', body);
  }

  study(id: string): Promise<Loaded<StudyDetail>> {
    return this.load<StudyDetail>(`api/studies/${encodeURIComponent(id)}`);
  }

  studyAgents(id: string): Promise<Loaded<StudyAgent[]>> {
    return this.load<StudyAgent[]>(`api/studies/${encodeURIComponent(id)}/agents`);
  }

  /** Whether its funds could pay the CEO `goal` a year after tax (the goal in the settings when left out). */
  studyPay(id: string, goal?: number): Promise<Loaded<StudyPay>> {
    return this.load<StudyPay>(`api/studies/${encodeURIComponent(id)}/pay${goal === undefined ? '' : `?goal=${goal}`}`);
  }

  studyFund(id: string, n: string): Promise<Loaded<SimReplay>> {
    return this.load<SimReplay>(`api/studies/${encodeURIComponent(id)}/funds/${encodeURIComponent(n)}`);
  }

  stopStudy(id: string): Promise<Sent<StudyDetail>> {
    return this.send<StudyDetail>(`api/studies/${encodeURIComponent(id)}/stop`);
  }

  deleteStudy(id: string): Promise<Sent<Studies>> {
    return this.send<Studies>(`api/studies/${encodeURIComponent(id)}/delete`);
  }

  /** Simulated funds on made-up markets: every batch, and what a new one would use. */
  simulations(): Promise<Loaded<Simulations>> {
    return this.load<Simulations>('api/sims');
  }

  startSimulations(body: SimPlanIn): Promise<Sent<SimBatchDetail>> {
    return this.send<SimBatchDetail>('api/sims', body);
  }

  /** One batch, with every run's progress or result. */
  simulation(batch: string): Promise<Loaded<SimBatchDetail>> {
    return this.load<SimBatchDetail>(`api/sims/${encodeURIComponent(batch)}`);
  }

  /** One finished run, day by day. */
  simulationReplay(batch: string, run: string): Promise<Loaded<SimReplay>> {
    return this.load<SimReplay>(`api/sims/${encodeURIComponent(batch)}/runs/${encodeURIComponent(run)}`);
  }

  stopSimulation(batch: string): Promise<Sent<SimBatchDetail>> {
    return this.send<SimBatchDetail>(`api/sims/${encodeURIComponent(batch)}/stop`);
  }

  deleteSimulation(batch: string): Promise<Sent<Simulations>> {
    return this.send<Simulations>(`api/sims/${encodeURIComponent(batch)}/delete`);
  }
}
