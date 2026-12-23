/**
 * Simulations (docs/simulations.md): what the pages say about a batch of simulated funds, and what one fund looked
 * like at any moment of its replay. Every number comes from the run as it happened; nothing between two recorded
 * values is made up. The simulated money moves at the daily close, bitcoin's price every hour, trades at their hour.
 */
import type { SimBatch, SimBatchDetail, SimOutcome, SimReplay, SimRun, Simulations } from '../../../contract/types.ts';
import { money, trend, type Trend } from './format.ts';
import { FLOOR_LABELS } from './pool-view.ts';
import { familyLabel } from './trainees-view.ts';

const HOUR_MS = 3_600_000;
const count = (n: number) => n.toLocaleString('en-US');
export const plural = (n: number, one: string, many = `${one}s`) => `${count(n)} ${n === 1 ? one : many}`;

/** `45 seconds`, `12 minutes`, `3.7 days`. */
export function duration(seconds: number): string {
  const s = Math.max(0, seconds);
  if (s < 90) return plural(Math.max(1, Math.round(s)), 'second');
  if (s < 90 * 60) return plural(Math.round(s / 60), 'minute');
  const [n, unit] = s < 48 * 3600 ? [s / 3600, 'hour'] : [s / 86400, 'day'];
  const shown = n < 10 ? Math.round(n * 10) / 10 : Math.round(n);
  return `${shown} ${unit}${shown === 1 ? '' : 's'}`;
}

// -- speed

export const SPEEDS = [10, 100, 1_000, 10_000, 100_000, 1_000_000];
export const DEFAULT_SPEED = 100_000;

/** `100x (all 365 days in 3.7 days)`: the speed, and how long watching the whole run takes at it. */
export function speedLabel(speed: number, days: number): string {
  return `${count(speed)}x (all ${count(days)} days in ${duration((days * 86400) / speed)})`;
}

// -- batches

export const RUN_STATES: Record<SimRun['state'], string> = {
  queued: 'Waiting',
  running: 'Running',
  done: 'Finished',
  stopped: 'Stopped',
  failed: 'Failed',
};

export const isActive = (b: Pick<SimBatch, 'state'>) => b.state === 'preparing' || b.state === 'running';

export function batchStatus(b: SimBatch): string {
  const left = b.seconds_left ? `, about ${duration(b.seconds_left)} left` : '';
  const failed = b.failed ? ` ${plural(b.failed, 'run')} failed.` : '';
  switch (b.state) {
    case 'preparing':
      return 'Reading the recorded prices. The first time, they are downloaded, which takes about a minute.';
    case 'running':
      return `${count(b.finished)} of ${plural(b.plan.runs, 'run')} finished${left}.${failed}`;
    case 'done':
      return `All ${plural(b.plan.runs, 'run')} finished.${failed}`.replace('All 1 run ', 'The run ');
    case 'stopped':
      return `Stopped after ${count(b.finished)} of ${plural(b.plan.runs, 'run')}.${failed}`;
    default:
      return b.error ?? 'The batch failed.';
  }
}

/** What each run was: `365 days, 25% randomness, 6 agents a room`. */
export function planText(p: SimBatch['plan']): string {
  return `${plural(p.runs, 'fund')}, ${count(p.days)} days each, ${Math.round(p.randomness * 100)}% randomness, ${plural(p.agents_per_room, 'agent')} a room`;
}

/** The answer the owner runs simulations for, in two sentences. */
export function safetyText(o: SimOutcome, days: number): string {
  const lasted = o.survived === o.runs ? `All ${plural(o.runs, 'fund')} stayed open to the end` : `${count(o.survived)} of ${plural(o.runs, 'fund')} stayed open to the end`;
  const extra =
    o.top_up > 0
      ? `To keep at least 9 in 10 open for all ${count(days)} days, the fund needs ${money(o.top_up)} more from you.`
      : o.survived === o.runs
        ? (o.runs === 1 ? 'It needed' : 'They needed') + ' no more money from you.'
        : 'At least 9 in 10 needed no more money from you.';
  return `${lasted.replace(/^All 1 fund stayed/, 'The fund stayed')}. ${extra}`;
}

export interface SimTile {
  label: string;
  value: string;
  sub: string;
  tone?: Trend;
}

const endTone = (v: number, o: Pick<SimOutcome, 'start_capital'>) => trend(v - o.start_capital, 1);

/** The spread first, the best last: the best of many runs is partly luck. */
export function outcomeTiles(o: SimOutcome, days: number): SimTile[] {
  return [
    { label: 'Funds still open', value: `${count(o.survived)} of ${count(o.runs)}`, sub: `${count(o.covered_costs)} earned enough to pay their costs` },
    { label: 'Money you would add', value: money(o.top_up), sub: `keeps 9 in 10 open for ${count(days)} days` },
    { label: 'Typical ending', value: money(o.typical), sub: `started with ${money(o.start_capital)}`, tone: endTone(o.typical, o) },
    { label: 'Worst ending', value: money(o.worst), sub: `1 in 10 ended below ${money(o.low)}`, tone: endTone(o.worst, o) },
    { label: 'Best ending', value: money(o.best), sub: 'partly luck: the best of many', tone: endTone(o.best, o) },
    { label: 'Beat holding bitcoin', value: `${count(o.beat_bitcoin)} of ${count(o.runs)}`, sub: 'paying the same costs' },
  ];
}

export interface RunRow {
  n: number;
  state: SimRun['state'];
  stateText: string;
  pick: string;
  progress: number;
  ended: string;
  endedTone: Trend;
  how: string;
  trading: string;
  tradingTone: Trend;
  costs: string;
  bitcoin: string;
  training: string;
  href: string | null;
}

const PICK_LABELS: [keyof SimOutcome['picks'], string][] = [
  ['best', 'Best'],
  ['typical', 'Typical'],
  ['worst', 'Worst'],
];

export function pickOf(o: SimOutcome | null, n: number): string {
  if (!o || o.runs < 2) return '';
  return PICK_LABELS.filter(([k]) => o.picks[k] === n).map(([, label]) => label).join(', ');
}

/** The best, typical and worst runs, each run once. */
export function picks(o: SimOutcome): { n: number; label: string }[] {
  const seen = new Map<number, string>();
  for (const [k] of PICK_LABELS) if (!seen.has(o.picks[k])) seen.set(o.picks[k], pickOf(o, o.picks[k]) || 'Only run');
  return [...seen].map(([n, label]) => ({ n, label }));
}

export function runRow(b: SimBatchDetail, r: SimRun): RunRow {
  const s = r.summary;
  return {
    n: r.n,
    state: r.state,
    stateText: r.state === 'running' ? `Day ${count(r.day)} of ${count(b.plan.days)}` : RUN_STATES[r.state],
    pick: pickOf(b.outcome, r.n),
    progress: r.state === 'done' ? 1 : r.day / b.plan.days,
    ended: money(s?.final),
    endedTone: s ? endTone(s.final, s) : 'flat',
    how: !s ? (r.error ?? '') : s.survived ? 'Stayed open' : `Closed after ${count(s.days)} days`,
    trading: money(s?.trading, { signed: true }),
    tradingTone: trend(s?.trading, 0.5),
    costs: money(s?.costs),
    bitcoin: money(s?.held_bitcoin),
    training: `${plural(s?.trials ?? r.trials, 'try', 'tries')}, ${count(s?.graduates ?? r.graduates)} passed`,
    href: s ? `/simulations/${b.id}/${r.n}` : null,
  };
}

/** Finished runs from most to least money left, then the ones still going. */
export function sortedRuns(b: SimBatchDetail): SimRun[] {
  const score = (r: SimRun) => (r.summary ? r.summary.final - r.summary.top_up : -Infinity);
  return b.runs.slice().sort((x, y) => (score(x) === score(y) ? x.n - y.n : score(y) - score(x)));
}

/** What each fund starts with and pays. Without costs entered in Settings a simulation can't answer the owner's question. */
export function costsText(s: Simulations): { text: string; missing: boolean } {
  const c = s.costs;
  if (!c || c.monthly <= 0) return { missing: true, text: `Each fund starts with ${money(s.start_capital)} and has no costs yet, so none can run out of money for them.` };
  const salary = c.salary > 0 ? `, ${money(c.salary)} of it your salary` : ' and no salary for you';
  return { missing: false, text: `Each fund starts with ${money(s.start_capital)} and pays ${money(c.monthly)} a month in costs${salary}.` };
}

// -- replay

/** Hours from the start at which the run is over: the day it closed, or its last day. */
export const lastHour = (r: SimReplay) => (r.closed ?? r.days) * 24;

const dayFormat = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric', year: 'numeric' });

/** The day an hour belongs to; a daily close belongs to the day it ends. */
export const dayOf = (hour: number) => Math.max(1, Math.ceil(hour / 24));

export function clockText(r: SimReplay, hour: number): { day: string; time: string } {
  const h = Math.min(Math.max(hour, 0), lastHour(r));
  const at = new Date(Date.parse(r.start + 'T00:00:00Z') + Math.floor(h) * HOUR_MS);
  return {
    day: `Day ${count(dayOf(h))} of ${count(r.days)}`,
    time: `${dayFormat.format(at)}, ${String(at.getUTCHours()).padStart(2, '0')}:00 UTC`,
  };
}

export type AgentStage = 'training' | 'graduated' | 'gave_up';

export interface AgentCell {
  id: string;
  family: string;
  stage: AgentStage;
  /** Trained within the last day. */
  working: boolean;
  generations: number;
  /** Best score on unseen data so far, or null before the first. */
  score: number | null;
}

export interface StrategyLine {
  name: string;
  floor: string;
  status: string;
  /** Simulated dollars the traders have in it at the last close. */
  inIt: number;
  made: number;
  who: string;
}

export interface OpenTrade {
  strategy: string;
  side: string;
  size: number;
  opened: number;
  closed: number | null;
  made: number | null;
}

export interface Frame {
  hour: number;
  day: number;
  money: number;
  trading: number;
  costs: number;
  btc: number;
  btcChange: number;
  tries: number;
  graduates: number;
  rooms: { name: string; families: string; agents: AgentCell[] }[];
  training: number;
  gaveUp: number;
  strategies: StrategyLine[];
  /** Made outside the strategies so far: hedges and the cost of moving money. */
  other: number;
  open: OpenTrade[];
  closed: OpenTrade[];
  tradesSoFar: number;
  over: boolean;
}

const STRATEGY_STATES: Record<string, string> = {
  warming_up: 'Proving itself',
  active: 'Can be traded',
  probation: 'On probation',
  retired: 'Retired',
};
export const RECENT_TRADES = 8;

/** Answers "what did the fund look like at hour h?" for one run; looks at nothing after h. */
export class Player {
  readonly replay: SimReplay;
  /** Per strategy, what it had made by the end of each day. */
  private readonly made: number[][];
  private readonly inIt: number[][];

  constructor(replay: SimReplay) {
    this.replay = replay;
    this.made = replay.strategies.map((s) => {
      const out = new Array<number>(replay.days + 1).fill(0);
      for (const [d, , gain] of s.held) out[d] = gain;
      for (let d = 1; d <= replay.days; d++) out[d] += out[d - 1];
      return out;
    });
    this.inIt = replay.strategies.map((s) => {
      const out = new Array<number>(replay.days + 1).fill(0);
      for (const [d, dollars] of s.held) out[d] = dollars;
      return out;
    });
  }

  at(hour: number): Frame {
    const r = this.replay;
    const h = Math.min(Math.max(hour, 0), lastHour(r));
    const day = Math.floor(h / 24);
    const btc = h < 1 ? r.btc[0] : r.btc_hours[Math.floor(h) - 1];
    const nav = r.nav[day];
    const trading = nav + r.costs[day] - r.nav[0];
    const strategies = r.strategies
      .map((s, i) => ({ s, i }))
      .filter(({ s }) => s.joined * 24 <= h)
      .map(({ s, i }): StrategyLine => {
        const state = s.states.filter(([d]) => d <= day).at(-1)?.[1];
        return {
          name: s.name,
          floor: FLOOR_LABELS[s.floor],
          status: STRATEGY_STATES[state ?? 'warming_up'] ?? state!,
          inIt: this.inIt[i][day],
          made: this.made[i][day],
          who: s.agent ? `found by agent ${s.agent}` : 'here from the start',
        };
      })
      .sort((a, b) => b.made - a.made);
    const cells = r.agents.filter((a) => a.born * 24 <= h).map((a) => ({ room: a.room, cell: agentCell(a, h) }));
    const rooms = r.rooms.map((room) => ({
      name: room.name,
      families: room.families.map(familyLabel).join(', '),
      agents: cells.filter((c) => c.room === room.id && c.cell.stage !== 'gave_up').map((c) => c.cell),
    }));
    const seen = r.trades.filter((t) => t[0] <= h);
    const trades = seen.map((t): OpenTrade => ({
      strategy: r.strategies[t[2]].name,
      side: t[3] === 1 ? 'Long' : t[3] === -1 ? 'Short' : 'Changed size',
      size: t[4],
      opened: t[0],
      closed: t[1] !== null && t[1] <= h ? t[1] : null,
      made: t[1] !== null && t[1] <= h ? t[5] : null,
    }));
    const isPosition = (_: OpenTrade, i: number) => seen[i][3] !== 0;
    return {
      hour: h,
      day,
      money: nav,
      trading,
      costs: r.costs[day],
      btc,
      btcChange: btc / r.btc[0] - 1,
      tries: r.trials[day],
      graduates: r.graduates[day],
      rooms,
      training: cells.filter((c) => c.cell.stage === 'training').length,
      gaveUp: cells.filter((c) => c.cell.stage === 'gave_up').length,
      strategies,
      other: trading - strategies.reduce((t, s) => t + s.made, 0),
      open: trades.filter((t, i) => isPosition(t, i) && t.closed === null),
      closed: trades
        .filter((t, i) => !isPosition(t, i) || t.closed !== null)
        .sort((a, b) => (b.closed ?? b.opened) - (a.closed ?? a.opened))
        .slice(0, RECENT_TRADES),
      tradesSoFar: seen.length,
      over: h >= lastHour(r),
    };
  }

  /** What had happened by `hour`, newest first. */
  events(hour: number, limit: number): SimReplay['events'] {
    const day = Math.floor(hour / 24);
    return this.replay.events.filter((e) => e[0] <= day).slice(-limit).reverse();
  }

  /** The hour of the next thing to happen after `hour`: an event or a trade; the end when nothing is left. */
  next(hour: number): number {
    const end = lastHour(this.replay);
    let best = end;
    for (const [d] of this.replay.events) if (d * 24 > hour) best = Math.min(best, d * 24);
    for (const t of this.replay.trades) {
      if (t[0] > hour) best = Math.min(best, t[0]);
      if (t[1] !== null && t[1] > hour) best = Math.min(best, t[1]);
    }
    return best;
  }
}

function agentCell(a: SimReplay['agents'][number], h: number): AgentCell {
  const done = a.generations.filter(([d]) => d * 24 <= h);
  const ended = a.ended !== null && a.ended * 24 <= h;
  return {
    id: a.id,
    family: familyLabel(a.family),
    stage: !ended ? 'training' : a.outcome === 'graduated' ? 'graduated' : 'gave_up',
    working: !ended && done.length > 0 && h - done.at(-1)![0] * 24 < 24,
    generations: done.length,
    score: done.at(-1)?.[1] ?? null,
  };
}

/** Where the money went, once the run is over: every line adds up to the change in money. */
export function moneyStory(p: Player): { label: string; amount: number }[] {
  const f = p.at(lastHour(p.replay));
  const lines = f.strategies.filter((s) => Math.abs(s.made) >= 0.5).map((s) => ({ label: s.name, amount: s.made }));
  if (Math.abs(f.other) >= 0.5) lines.push({ label: 'Hedges and the cost of moving money', amount: f.other });
  const c = p.replay.costs_monthly;
  const salary = c.monthly > 0 ? f.costs * (c.salary / c.monthly) : 0;
  if (salary >= 0.5) lines.push({ label: 'Your salary', amount: -salary });
  if (f.costs - salary >= 0.5) lines.push({ label: 'Other costs', amount: salary - f.costs });
  return lines;
}

/** How the run ended, in words. */
export function endingText(r: SimReplay): string {
  const s = r.summary;
  if (!s.survived) return `The fund closed on day ${count(s.days)} with ${money(s.final)} left. ${money(s.top_up)} more from you would have kept it open to the end.`;
  return `The fund was still open after ${count(s.days)} days with ${money(s.final)}. It started with ${money(s.start_capital)}.`;
}
