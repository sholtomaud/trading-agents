/**
 * View helpers for the strategy pool pages: the fund overview, floors, strategies and traders
 * (docs/rooms-plan.md, Amendment 2). Forward paper results decide every rank; backtest numbers are
 * shown beside them, labelled, and never change an order here.
 */
import type {
  FloorCurve,
  FloorSummary,
  GateSetting,
  Holding,
  LabPulse,
  StrategySummary,
  Trader,
} from '../../../contract/types.ts';
import { pct, trend, type Trend } from './format.ts';
import { familyLabel, sharpe } from './trainees-view.ts';

const MINUS = '−';
const DASH = '—';

/** Forward days before a strategy is ranked, where the response does not say (the server's default). */
export const MIN_DAYS_DEFAULT = 14;

export type FloorId = StrategySummary['floor'];
export type StrategyStatus = StrategySummary['status'];

export const FLOOR_LABELS: Record<FloorId, string> = {
  directional: 'Directional',
  market_neutral: 'Market-neutral',
};
export const floorLabel = (id: string) => FLOOR_LABELS[id as FloorId] ?? id;

export const STATUS_LABELS: Record<StrategyStatus, string> = {
  active: 'Active',
  warming_up: 'Warming up',
  probation: 'Probation',
  retired: 'Retired',
};

export const STYLE_LABELS: Record<Trader['style'], string> = {
  top1: 'Top 1',
  top3: 'Top 3',
  inverse_vol: 'Inverse volatility',
  momentum: 'Momentum',
  diversifier: 'Diversifier',
};
export const styleLabel = (s: string) => STYLE_LABELS[s as Trader['style']] ?? s;

const missing = (v: number | null | undefined): v is null | undefined =>
  v === null || v === undefined || Number.isNaN(v);

function signed(v: number, digits: number): string {
  const s = Math.abs(v).toFixed(digits);
  return (v < 0 && Number(s) !== 0 ? MINUS : '+') + s;
}

/** A value already in percent (3.2 means 3.2%): `+3.20%`. */
export function pctPoints(v: number | null | undefined): string {
  return missing(v) ? DASH : signed(v, 2) + '%';
}

/** Percentage points: `+1.25 pp`. */
export function ppText(v: number | null | undefined): string {
  return missing(v) ? DASH : signed(v, 2) + ' pp';
}

/** A drawdown fraction as its magnitude: `8.00%`. */
export function ddText(v: number | null | undefined): string {
  return pct(v, { signed: false });
}

/** A 0..1 share: `40.0%`. */
export function shareText(v: number): string {
  return (v * 100).toFixed(1) + '%';
}

export function holdingsText(holdings: Holding[]): string {
  if (!holdings.length) return 'Cash: no strategy held';
  return holdings.map((h) => `${h.strategy_name} ${shareText(h.weight)}`).join(' · ');
}

/** Tone for a value in percent. */
const pctTone = (v: number | null | undefined): Trend => trend(v, 0.005);

export function forwardDaysText(s: Pick<StrategySummary, 'status' | 'forward'>, minDays: number): string {
  const d = s.forward.days;
  if (s.status === 'warming_up') return `warming up (${Math.min(d, minDays)}/${minDays} days)`;
  return `${d} day${d === 1 ? '' : 's'}`;
}

export interface LinkText {
  text: string;
  href: string | null;
}

/** Who found it: a lab trainee (linked), or velez-agent for a seed (linked to its trial when known). */
export function discoveredBy(s: Pick<StrategySummary, 'source' | 'discovered_by'>, trialId: string | null = null): LinkText {
  if (s.source === 'seed') {
    return { text: `${s.discovered_by ?? 'velez-agent'} (seed)`, href: trialId ? `/trials/${encodeURIComponent(trialId)}` : null };
  }
  if (!s.discovered_by) return { text: DASH, href: null };
  return { text: s.discovered_by, href: `/trainees/${encodeURIComponent(s.discovered_by)}` };
}

export type SortKey = 'forward' | 'return' | 'drawdown' | 'days' | 'name';

export const SORT_OPTIONS: { value: SortKey; label: string }[] = [
  { value: 'forward', label: 'Forward Sharpe (rank)' },
  { value: 'return', label: 'Forward return' },
  { value: 'drawdown', label: 'Smallest drawdown' },
  { value: 'days', label: 'Forward days' },
  { value: 'name', label: 'Name' },
];

/** Ranked strategies first, then warming up, then probation, then retired (and anything else unranked). */
function group(s: StrategySummary): number {
  if (s.rank !== null && s.status !== 'retired') return 0;
  if (s.status === 'warming_up') return 1;
  if (s.status === 'probation') return 2;
  if (s.status === 'retired') return 4;
  return 3;
}

const desc = (a: number | null, b: number | null) =>
  (b ?? Number.NEGATIVE_INFINITY) - (a ?? Number.NEGATIVE_INFINITY);
const asc = (a: number | null, b: number | null) =>
  (a ?? Number.POSITIVE_INFINITY) - (b ?? Number.POSITIVE_INFINITY);

/**
 * A copy in leaderboard order. Only forward results order it: the ranked group by `key`, the
 * warming-up group by forward days. Backtest numbers never take part.
 */
export function sortStrategies(rows: StrategySummary[], key: SortKey = 'forward'): StrategySummary[] {
  const within = (a: StrategySummary, b: StrategySummary): number => {
    switch (key) {
      case 'return':
        return desc(a.forward.return_pct, b.forward.return_pct);
      case 'drawdown':
        return asc(a.forward.max_drawdown, b.forward.max_drawdown);
      case 'days':
        return b.forward.days - a.forward.days;
      case 'name':
        return a.name.localeCompare(b.name);
      default:
        return desc(a.forward.sharpe, b.forward.sharpe) || asc(a.rank, b.rank);
    }
  };
  return rows.slice().sort((a, b) => {
    const g = group(a) - group(b);
    if (g) return g;
    if (group(a) === 1 && key === 'forward') return b.forward.days - a.forward.days || a.name.localeCompare(b.name);
    return within(a, b) || a.name.localeCompare(b.name);
  });
}

export function filterStrategies(rows: StrategySummary[], { floor = '', status = '' }: { floor?: string; status?: string }) {
  return rows.filter((s) => (!floor || s.floor === floor) && (!status || s.status === status));
}

export interface LeaderboardRow {
  id: string;
  href: string;
  rank: string;
  name: string;
  floor: string;
  family: string;
  source: string;
  discoveredBy: LinkText;
  days: string;
  ret: string;
  retTone: Trend;
  sharpe: string;
  maxDd: string;
  vsBh: string;
  vsBhTone: Trend;
  btSharpe: string;
  btDeflated: string;
  traders: string;
  status: string;
  statusKey: StrategyStatus;
  spark: number[];
}

export function leaderboardRow(s: StrategySummary, minDays: number): LeaderboardRow {
  return {
    id: s.id,
    href: `/strategies/${encodeURIComponent(s.id)}`,
    rank: s.rank === null ? DASH : String(s.rank),
    name: s.name,
    floor: floorLabel(s.floor),
    family: familyLabel(s.family),
    source: s.source === 'seed' ? 'Seed' : 'Lab',
    discoveredBy: discoveredBy(s),
    days: forwardDaysText(s, minDays),
    ret: pctPoints(s.forward.return_pct),
    retTone: pctTone(s.forward.return_pct),
    sharpe: sharpe(s.forward.sharpe),
    maxDd: ddText(s.forward.max_drawdown),
    vsBh: ppText(s.forward.vs_benchmark_pct),
    vsBhTone: pctTone(s.forward.vs_benchmark_pct),
    btSharpe: sharpe(s.backtest.sharpe),
    btDeflated: missing(s.backtest.deflated_sharpe) ? DASH : s.backtest.deflated_sharpe.toFixed(2),
    traders: String(s.traders),
    status: STATUS_LABELS[s.status] ?? s.status,
    statusKey: s.status,
    spark: s.spark,
  };
}

/** Best rank first; unranked floors last, by name. */
export function rankFloors<T extends Pick<FloorSummary, 'rank' | 'name'>>(floors: T[]): T[] {
  return floors.slice().sort((a, b) => asc(a.rank, b.rank) || a.name.localeCompare(b.name));
}

/** Each point as the change since the first (0.02 = +2%); empty when there is no usable start. */
export function normalise(points: [string, number][]): [string, number][] {
  const first = points[0]?.[1];
  if (!first) return [];
  return points.map(([d, v]) => [d, (v - first) / first]);
}

export type CurveTone = 'accent' | 'warn' | 'muted' | 'up';
const CURVE_TONES: CurveTone[] = ['accent', 'warn', 'muted', 'up'];

export interface CurveSeries {
  key: string;
  label: string;
  points: [string, number][];
  tone: CurveTone;
}

/** One line per floor on a shared percent axis. */
export function curveSeries(curves: FloorCurve[]): CurveSeries[] {
  return curves.map((c, i) => ({
    key: `floor-${c.floor}`,
    label: c.name,
    points: normalise(c.equity),
    tone: CURVE_TONES[i % CURVE_TONES.length],
  }));
}

export interface GateRow {
  name: string;
  label: string;
  value: string;
  bounds: string;
  setBy: string;
  when: string;
  reason: string;
  /** The bots cannot move it. */
  fixed: boolean;
}

const SET_BY: Record<GateSetting['set_by'], string> = {
  config: 'Config (.ini)',
  room_manager: 'Room manager (bot)',
  floor_supervisor: 'Floor supervisor (bot)',
};

export function gateRows(settings: GateSetting[]): GateRow[] {
  return settings.map((g) => {
    const whole = g.name === 'gate_min_trades';
    const f = (v: number) => (whole ? String(Math.round(v)) : v.toFixed(2));
    const fixed = whole || g.lo === g.hi;
    return {
      name: g.name,
      label: g.label,
      value: f(g.value),
      bounds: fixed ? 'fixed' : `${f(g.lo)} to ${f(g.hi)}`,
      setBy: SET_BY[g.set_by] ?? g.set_by,
      when: g.changed_at ? g.changed_at.slice(0, 10) : DASH,
      reason: g.reason ?? 'Not changed since start',
      fixed,
    };
  });
}

export interface PulseItem {
  label: string;
  value: string;
  sub: string;
}

const count = (n: number) => n.toLocaleString('en-US');

/** The lab at a glance; empty when the lab is off. */
export function labPulseItems(lab: LabPulse): PulseItem[] {
  if (!lab.enabled) return [];
  return [
    { label: 'Training', value: count(lab.searching), sub: 'agents searching for a strategy' },
    { label: 'Evaluating', value: count(lab.evaluating), sub: 'candidates waiting on the test window' },
    { label: 'Graduated', value: count(lab.graduated), sub: 'passed the gate, now in a pool' },
    { label: 'Trials run', value: count(lab.trials), sub: 'backtests in the lab ledger' },
    { label: 'Workers', value: count(lab.workers), sub: 'processes running backtests now' },
    { label: 'New in 7 days', value: count(lab.discovered_7d), sub: 'strategies added to the pools' },
  ];
}

export interface Message {
  title: string;
  text: string;
}

/** What a page shows instead of data: the pool is starting (503), not found (404), or no server. */
export function loadMessage(state: 'starting' | 'missing' | 'offline', what: string, id = ''): Message {
  if (state === 'starting') {
    return {
      title: 'The strategy pool is starting',
      text: 'The server is still building the pool from the archive. This page fills in by itself when it is ready.',
    };
  }
  if (state === 'missing') {
    return { title: `${what[0].toUpperCase()}${what.slice(1)} not found`, text: `There is no ${what} called “${id}”.` };
  }
  return { title: 'Server unreachable', text: 'Could not reach the agent server. Retrying…' };
}
