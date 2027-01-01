/**
 * Studies (docs/simulations.md): agents trained once on recorded prices, then thousands of simulated funds. What the
 * page says about one, from GET /api/studies. All simulated money.
 */
import type { SimBatch, Study, StudyAgent, StudyDetail, StudyMember } from '../../../contract/types.ts';
import type { SimChartData } from '../components/sim-chart/sim-chart.ts';
import { batchStatus, duration, isActive, planText, plural } from './sim-view.ts';
import { familyLabel } from './trainees-view.ts';

const count = (n: number) => n.toLocaleString('en-US');
const dayFormat = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric', year: 'numeric' });
const day = (iso: string) => dayFormat.format(new Date(`${iso}T00:00:00Z`));

export const studyActive = (s: Pick<Study, 'state'>) => s.state === 'preparing' || s.state === 'training' || s.state === 'simulating';
export const studyTitle = (s: Study) => plural(s.plan.funds, 'simulated fund');

export function studyStatus(s: Study): string {
  const left = s.seconds_left ? ` About ${duration(s.seconds_left)} left.` : '';
  const all = plural(s.plan.funds, 'fund');
  switch (s.state) {
    case 'preparing':
      return 'Reading the recorded prices. The first time, they are downloaded, which takes about a minute.';
    case 'training':
      return `Step 1 of 2: ${plural(s.training!.agents, 'agent')} are training on real prices. ${count(s.training!.tried)} strategies tried, ${plural(s.training!.passed, 'agent')} passed.${left}`;
    case 'simulating':
      return `Step 2 of 2: ${count(s.finished)} of ${all} simulated.${left}`;
    case 'done':
      return s.finished === s.plan.funds ? `All ${all} simulated.`.replace('All 1 fund ', 'The fund was ')
        : `${count(s.finished)} of ${all} simulated. ${count(s.plan.funds - s.finished)} failed; the server’s log says why.`;
    case 'stopped':
      return s.finished ? `Stopped after ${count(s.finished)} of ${all}.` : 'Stopped before any fund was simulated.';
    default:
      return s.error ?? 'It failed.';
  }
}

/** How much of the stage under way is done, 0 to 1. */
export function studyProgress(s: Study): number {
  if (s.state === 'training') return s.training?.share ?? 0;
  return s.state === 'preparing' ? 0 : s.finished / s.plan.funds;
}

export interface StatementRow {
  kind: 'start' | 'floor' | 'agent' | 'spend' | 'total';
  label: string;
  sub: string;
  average: number;
  low: number | null;
  high: number | null;
  /** In how many funds it made money. */
  won: string;
}

/** A floor lists the agents that moved the money most; the others share a line. */
const MOST = 20;

/** The average fund from its starting money to what was left: each floor with its agents, then each cost. Averages add up. */
export function statement(s: StudyDetail): StatementRow[] {
  const o = s.outcome;
  if (!o) return [];
  const of = (n: number) => `${count(n)} of ${count(o.runs)}`;
  const plain = (kind: StatementRow['kind'], label: string, average: number, sub = ''): StatementRow => ({ kind, label, sub, average, low: null, high: null, won: '' });
  const member = (a: StudyMember): StatementRow => ({
    kind: 'agent', label: a.agent ? `Agent ${a.agent}` : 'Starting strategy',
    sub: `${familyLabel(a.family)}, used in ${of(a.traded)} funds${a.passed ? '' : '. Failed the final test, let in because you asked'}`, average: a.average, low: a.low, high: a.high, won: of(a.won),
  });
  const rows = [plain('start', 'Starting money', o.start_capital)];
  for (const f of s.floors) {
    const sub = f.agents.some((a) => a.agent) ? '' : f.agents.length ? 'No new agent passed' : 'No agent passed, so it held cash';
    rows.push({ kind: 'floor', label: `${f.name} floor`, sub, average: f.average, low: f.low, high: f.high, won: f.agents.length ? of(f.won) : '' });
    const most = f.agents.slice().sort((a, b) => Math.abs(b.average) - Math.abs(a.average)).slice(0, MOST);
    const rest = f.agents.filter((a) => !most.includes(a));
    rows.push(...f.agents.filter((a) => most.includes(a)).map(member));
    if (rest.length) rows.push(plain('agent', plural(rest.length, 'other agent'), rest.reduce((t, a) => t + a.average, 0)));
    if (Math.abs(f.other) >= 0.5) rows.push(plain('agent', 'Hedges and the cost of moving money', f.other));
  }
  rows.push(...s.spend.map((x) => plain('spend', x.label, -x.average)));
  const total = rows.filter((r) => r.kind !== 'agent').reduce((t, r) => t + r.average, 0);
  return [...rows, plain('total', 'Left at the end', total)];
}

const PICKS: Record<string, string> = { worst: 'Worst', best: 'Best', typical: 'Typical' };

export function studyChart(s: StudyDetail): SimChartData {
  const lines = s.lines.slice().sort((a, b) => Object.keys(PICKS).indexOf(a.pick) - Object.keys(PICKS).indexOf(b.pick));
  return {
    label: `Money left by day in ${plural(s.finished, 'simulated fund')}: the middle eight in ten, and the best, typical and worst`,
    days: s.plan.days,
    legend: false,
    height: 280,
    band: s.band.map(([d, low, , high]) => [d, low, high]),
    lines: lines.map((l) => ({ key: l.pick, label: `${PICKS[l.pick]} fund`, points: l.points, role: l.pick === 'typical' ? 'main' : 'second', end: PICKS[l.pick] })),
  };
}

const RESULTS: Record<StudyAgent['outcome'], string> = {
  passed: 'Passed, trades in the funds',
  failed: 'Failed the final test',
  training: 'Not good enough for the final test',
  replaced: 'Stopped improving, was replaced',
};

export interface AgentLine {
  id: string;
  family: string;
  result: string;
  why: string;
  passed: boolean;
  tried: number;
  score: number | null;
}

export function agentLine(a: StudyAgent): AgentLine {
  return { id: a.id, family: familyLabel(a.family), result: RESULTS[a.outcome], why: a.why ?? '', passed: a.outcome === 'passed', tried: a.tried, score: a.score };
}

export function agentsText(s: Study): string {
  const t = s.training;
  if (!t || !s.history) return '';
  return `${plural(t.agents, 'agent')} trained on real prices from ${day(s.history.first)} to ${day(s.history.last)} and tried ${count(t.tried)} strategies. ${count(t.tested)} reached the final test and ${count(t.passed)} passed.`;
}

export function studyNote(s: Study): string {
  const h = s.history;
  return h ? `Each fund trades on a made-up market: real days from ${day(h.held_first)} to ${day(h.held_last)} in a new order, with some randomness. No agent trained on those days.${h.recorded_for_tests ? ' (The small recording used for tests.)' : ''}` : '';
}

// -- the list on /simulations

export interface ListRow {
  href: string;
  name: string;
  sub: string;
  created: string;
  status: string;
  /** 0 to 1 while it runs, null when it is over. */
  progress: number | null;
  open: string;
  typical: number | null;
  topUp: number | null;
}

/** Both kinds of simulation, newest first. */
export function batchesAndStudies(studies: Study[], batches: SimBatch[]): ListRow[] {
  const row = (x: Study | SimBatch) => ({
    created: x.created_at, open: x.outcome ? `${count(x.outcome.survived)} of ${count(x.outcome.runs)}` : '—',
    typical: x.outcome?.typical ?? null, topUp: x.outcome?.top_up ?? null,
  });
  return [
    ...studies.map((s): ListRow => ({ ...row(s), href: `/simulations/many/${s.id}`, name: studyTitle(s), sub: `${count(s.plan.days)} days each, ${s.plan.everyone ? 'best agents let in, passed or not' : 'agents trained first'}`, status: studyStatus(s), progress: studyActive(s) ? studyProgress(s) : null })),
    ...batches.map((b): ListRow => ({ ...row(b), href: `/simulations/${b.id}`, name: `Simulation ${b.id}`, sub: planText(b.plan), status: batchStatus(b), progress: isActive(b) ? b.finished / b.plan.runs : null })),
  ].sort((a, b) => Date.parse(b.created) - Date.parse(a.created));
}
