/**
 * View models of the Trainees pages: the lab's rooms, the table of trainee agents and one agent's
 * training view. Every score here is a backtest (train, validation or test window, after full
 * costs); none of it is forward paper evidence, which only the Trading floor shows.
 */
import type {
  LabAgentPage,
  LabAgentSummary,
  LabGateVerdict,
  LabRooms,
  LabStateCounts,
  LabCurvePoint,
} from '../../../contract/types.ts';
import { linearScale, linePath, niceTicks, type Point } from './chart-scale.ts';
import { pct, type Trend } from './format.ts';

const MINUS = '−';
const DASH = '—';
const count = new Intl.NumberFormat('en-US');

export type AgentState = LabAgentSummary['state'];

export const STATE_LABELS: Record<AgentState, string> = {
  idle: 'Idle',
  searching: 'Searching',
  evaluating: 'On test window',
  graduated: 'Graduated',
  struck: 'Struck',
  retired: 'Retired',
};
const STATES = Object.keys(STATE_LABELS) as AgentState[];

export const FAMILY_LABELS: Record<string, string> = {
  velez_gate: 'velez_gate genome',
  trend: 'trend + vol target',
  carry: 'funding carry',
  mean_reversion: 'mean reversion',
  breakout: 'breakout',
  neuro: 'neuroevolution (NEAT)',
  minute_reversal: 'minute reversal',
  minute_breakout: 'minute breakout',
  lead_lag: 'lead-lag (minutes)',
  explorer: 'explorer (finds its own style)',
};
export const familyLabel = (f: string) => FAMILY_LABELS[f] ?? f;

export const SORTS = [
  ['validation', 'Best validation Sharpe'],
  ['train', 'Best train Sharpe'],
  ['trials', 'Trials'],
  ['generation', 'Generation'],
  ['activity', 'Last activity'],
  ['id', 'Agent id'],
] as const;

/** A Sharpe ratio to two decimals with a real minus sign; a dash when there is none. */
export function sharpe(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return DASH;
  const s = Math.abs(v).toFixed(2);
  return v < 0 && s !== '0.00' ? MINUS + s : s;
}

const tone = (v: number | null | undefined): Trend =>
  v === null || v === undefined ? 'flat' : v >= 0.005 ? 'up' : v <= -0.005 ? 'down' : 'flat';

export const roomName = (id: string) => id.replace(/^room-(\d+)$/, 'Room $1');

/** `20 min ago`, `3 h ago`, `2 d ago`, `just now`. */
export function ago(ts: string, now: number): string {
  const s = Math.max(0, (now - Date.parse(ts)) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

export interface AgentsFilter {
  room: string;
  state: string;
  family: string;
  sort: string;
  offset: number;
  limit: number;
}

/** The query string of GET /api/lab/agents: only the filters that are set. */
export function agentsQuery(f: AgentsFilter): string {
  const q = new URLSearchParams();
  if (f.room) q.set('room', f.room);
  if (f.state) q.set('state', f.state);
  if (f.family) q.set('family', f.family);
  q.set('sort', f.sort);
  q.set('limit', String(f.limit));
  q.set('offset', String(f.offset));
  return q.toString();
}

export function pageInfo(total: number, offset: number, limit: number) {
  if (!total) return { label: 'No trainees', prev: null, next: null };
  const to = Math.min(total, offset + limit);
  return {
    label: `${count.format(offset + 1)}–${count.format(to)} of ${count.format(total)}`,
    prev: offset > 0 ? Math.max(0, offset - limit) : null,
    next: to < total ? offset + limit : null,
  };
}

export function stateChips(c: LabStateCounts) {
  return STATES.map((state) => ({ state, label: STATE_LABELS[state], count: c[state] ?? 0 }));
}

export interface TraineeRow {
  id: string;
  href: string;
  room: string;
  family: string;
  state: AgentState;
  stateLabel: string;
  generation: string;
  trials: string;
  train: string;
  trainTone: Trend;
  validation: string;
  validationTone: Trend;
  test: string;
  testTone: Trend;
  activity: string;
  note: string | null;
}

export function testText(t: LabAgentSummary['test']): { text: string; tone: Trend } {
  if (!t) return { text: 'not tested', tone: 'flat' };
  return { text: `${t.passed ? 'passed' : 'failed'} · Sharpe ${sharpe(t.sharpe)}`, tone: t.passed ? 'up' : 'down' };
}

export function traineeRows(page: LabAgentPage, now: number): TraineeRow[] {
  return page.agents.map((a) => {
    const t = testText(a.test);
    return {
      id: a.id,
      href: `/trainees/${encodeURIComponent(a.id)}`,
      room: roomName(a.room_id),
      family: familyLabel(a.family),
      state: a.state,
      stateLabel: STATE_LABELS[a.state],
      generation: count.format(a.generation),
      trials: count.format(a.trials),
      train: sharpe(a.best_train),
      trainTone: tone(a.best_train),
      validation: sharpe(a.best_validation),
      validationTone: tone(a.best_validation),
      test: t.text,
      testTone: t.tone,
      activity: ago(a.last_activity, now),
      note: a.note,
    };
  });
}

const FLOORS = { directional: 'Directional floor', market_neutral: 'Market-neutral floor' } as const;

export function roomCards(lab: LabRooms) {
  return lab.rooms.map((r) => ({
    id: r.id,
    title: r.name,
    floor: FLOORS[r.floor],
    families: r.families.map(familyLabel).join(', '),
    universe: r.universe.join(', '),
    states: stateChips(r.states).filter((s) => s.state !== 'retired'),
    stats: [
      { label: 'Learning', value: count.format(r.agents) },
      { label: 'Trials', value: count.format(r.trials) },
      { label: 'Tested', value: count.format(r.tests) },
      { label: 'Graduated', value: count.format(r.graduations) },
      { label: 'Compute share', value: `${Math.round(r.compute_share * 100)}%` },
      { label: 'Archive', value: `${count.format(r.archive.filled)} / ${count.format(r.archive.cells)}` },
    ],
    jobs: `${count.format(r.jobs.queued)} queued · ${count.format(r.jobs.running)} running · ${count.format(r.jobs.done)} done · ${count.format(r.jobs.failed)} failed`,
    retired: `${count.format(r.states.retired)} retired`,
  }));
}

/** The last day inside a half-open window. */
export function lastDay(end: string): string {
  return new Date(Date.parse(end + 'T00:00:00Z') - 86_400_000).toISOString().slice(0, 10);
}

export function windowText(w: { start: string; end: string }): string {
  return `${w.start} to ${lastDay(w.end)}`;
}

export interface CurveModel {
  width: number;
  height: number;
  plot: { left: number; top: number; right: number; bottom: number };
  lines: { key: 'median' | 'train' | 'validation'; d: string }[];
  dots: { key: 'validation'; x: number; y: number }[];
  yTicks: { value: number; y: number; label: string }[];
  xTicks: { value: number; x: number; label: string }[];
}

/**
 * The training curve: best and median train Sharpe of each generation, and the validation Sharpe of
 * the candidate it picked. A generation without a value leaves a gap. Null before two generations.
 */
export function trainingCurve(curve: LabCurvePoint[], width: number, height: number): CurveModel | null {
  if (curve.length < 2) return null;
  const plot = { left: 44, top: 10, right: width - 12, bottom: height - 26 };
  const values = curve
    .flatMap((c) => [c.best_train, c.median_train, c.validation])
    .filter((v): v is number => v !== null && Number.isFinite(v))
    .concat([0]);
  const y = niceTicks(Math.min(...values), Math.max(...values), 4);
  const g0 = curve[0].generation;
  const g1 = curve.at(-1)!.generation;
  const sx = linearScale([g0, g1], [plot.left, plot.right]);
  const sy = linearScale([y.lo, y.hi], [plot.bottom, plot.top]);
  const series = (key: 'median' | 'train' | 'validation', pick: (c: LabCurvePoint) => number | null) => {
    const segments: Point[][] = [[]];
    for (const c of curve) {
      const v = pick(c);
      if (v === null || !Number.isFinite(v)) {
        if (segments.at(-1)!.length) segments.push([]);
      } else segments.at(-1)!.push([sx(c.generation), sy(v)]);
    }
    return { key, d: segments.filter((s) => s.length).map(linePath).join('') };
  };
  const lines = [
    series('median', (c) => c.median_train),
    series('train', (c) => c.best_train),
    series('validation', (c) => c.validation),
  ];
  const dots = curve
    .filter((c) => c.validation !== null)
    .map((c) => ({ key: 'validation' as const, x: sx(c.generation), y: sy(c.validation!) }));
  const xt = niceTicks(g0, g1, Math.min(8, Math.max(1, g1 - g0)));
  const step = Math.max(1, xt.step);
  const xTicks = [];
  for (let g = Math.ceil(g0 / step) * step; g <= g1; g += step) {
    xTicks.push({ value: g, x: sx(g), label: String(g) });
  }
  return {
    width,
    height,
    plot,
    lines,
    dots,
    yTicks: y.ticks.map((value) => ({ value, y: sy(value), label: sharpe(value).replace(/\.00$/, '') })),
    xTicks,
  };
}

export function gateView(v: LabGateVerdict) {
  return {
    title: v.passed ? 'Passed the gate' : 'Failed the gate',
    tone: (v.passed ? 'up' : 'down') as Trend,
    reasons: v.reasons.map((r) => ({ text: r.text, passed: r.passed, mark: r.passed ? '✓' : '✗' })),
    window: `Test window ${windowText(v.window as { start: string; end: string })}`,
    deflated: `Deflated Sharpe ${v.deflated_sharpe === null ? DASH : v.deflated_sharpe.toFixed(2)} with N = ${count.format(v.n_trials)} trials in the room`,
    metrics: v.metrics,
  };
}

const BEHAVIOUR = [
  ['Holding time', 'hours ← log scale → a year'],
  ['Turnover', 'low → high, per day'],
  ['Net exposure', 'short ← 0.5 neutral → long'],
  ['Long share', 'all short ← → all long'],
] as const;

export function behaviourBars(b: number[]) {
  return BEHAVIOUR.map(([label, hint], i) => ({
    label,
    hint,
    value: b[i] ?? 0,
    percent: Math.round((b[i] ?? 0) * 100),
  }));
}

export const ret = (v: number | null | undefined) => pct(v);
