/**
 * What a trial page shows, as plain data: its KPI tiles, trade rows and candidate details.
 */
import type { Candidate, Trade, Trial } from '../../../contract/types.ts';
import { formatEventTime, money, pct, price, trend, type Trend } from './format.ts';
import type { Kpi } from './home-view.ts';
import { currentDrawdown, feesPct } from './risk.ts';
import {
  benchmarkReturnPct,
  daysElapsed,
  engineLabel,
  excessReturn,
  hasResults,
  lastMarkDate,
  maxDrawdown,
  pnl,
  returnPct,
  startCapital,
} from './trial-metrics.ts';

const DASH = '—';
const tone = (v: number | null): Trend => (v === null ? 'flat' : trend(v, 0.00005));

export function trialKpis(t: Trial): Kpi[] {
  const results = hasResults(t);
  const p = pnl(t);
  const bench = benchmarkReturnPct(t);
  const excess = excessReturn(t);
  const open = t.open_positions.length;
  return [
    results
      ? { label: 'P&L', value: money(p, { signed: true }), sub: `${pct(returnPct(t))} on ${money(startCapital(t))}`, tone: trend(p) }
      : { label: 'P&L', value: DASH, sub: 'no completed day yet', tone: 'flat' },
    {
      label: 'vs BTC',
      value: pct(excess),
      sub: bench === null ? 'no benchmark yet' : `${t.benchmark?.name ?? 'Benchmark'} ${pct(bench)}`,
      tone: tone(excess),
    },
    results
      ? {
          label: 'Max drawdown',
          value: pct(maxDrawdown(t), { signed: false }),
          sub: `now ${pct(currentDrawdown(t), { signed: false })} below peak`,
          tone: 'flat',
        }
      : { label: 'Max drawdown', value: DASH, sub: 'no completed day yet', tone: 'flat' },
    {
      label: 'Fees paid',
      value: money(t.fees_paid, { decimals: 2 }),
      sub: `${pct(feesPct(t), { signed: false })} of start capital`,
      tone: 'flat',
    },
    { label: 'Trades', value: String(t.trade_count), sub: open ? `${open} open` : 'none open', tone: 'flat' },
    {
      label: 'Days elapsed',
      value: `${daysElapsed(t)} of ${t.planned_days}`,
      sub: results ? `marked to ${lastMarkDate(t)}` : `since ${t.trial_start}`,
      tone: 'flat',
    },
  ];
}

export interface TradeRow {
  key: string;
  state: 'open' | 'closed';
  symbol: string;
  side: string;
  entry: string;
  exit: string;
  entryPrice: string;
  exitPrice: string;
  notional: string;
  fee: string;
  pnl: string;
  tone: Trend;
}

const isOpen = (t: Trade) => t.exit_time === null;

/** Open positions first (newest entry first), then closed trades (newest exit first). */
export function tradeRows(trades: Trade[]): TradeRow[] {
  const sorted = trades.slice().sort((a, b) => {
    if (isOpen(a) !== isOpen(b)) return isOpen(a) ? -1 : 1;
    const ka = a.exit_time ?? a.entry_time;
    const kb = b.exit_time ?? b.entry_time;
    return kb.localeCompare(ka) || b.index - a.index;
  });
  return sorted.map((t) => ({
    key: `${t.trial_id}:${t.index}`,
    state: isOpen(t) ? 'open' : 'closed',
    symbol: t.symbol,
    side: t.side,
    entry: formatEventTime(t.entry_time),
    exit: t.exit_time === null ? 'open' : formatEventTime(t.exit_time),
    entryPrice: price(t.entry_price),
    exitPrice: price(t.exit_price),
    notional: money(t.notional),
    fee: money(t.fee, { decimals: 2 }),
    pnl: t.pnl === null ? DASH : money(t.pnl, { signed: true, decimals: 2 }),
    tone: t.pnl === null ? 'flat' : trend(t.pnl),
  }));
}

/** Engine, bar, freeze and start dates and planned length, from the trial. */
export function candidateDetails(t: Trial): [string, string][] {
  return [
    ['Engine', `${engineLabel(t.engine)} (${t.engine})`],
    ['Bar', t.bar ?? 'daily marks, no bar'],
    ['Frozen on', t.frozen_on],
    ['Trial start', t.trial_start],
    ['Planned days', String(t.planned_days)],
  ];
}

/** Shown elsewhere on the page, or not configuration (`test` holds the frozen backtest results). */
const NOT_CONFIG = new Set(['id', 'name', 'engine', 'trial_start', 'why', 'caveat', 'frozen_on', 'bar', 'test']);

function scalar(v: unknown): string | null {
  if (v === null) return 'null';
  if (typeof v === 'string') return v;
  if (typeof v === 'number' || typeof v === 'boolean') return String(v);
  return null;
}

function flatten(key: string, v: unknown, out: [string, string][]) {
  const s = scalar(v);
  if (s !== null) {
    out.push([key, s]);
  } else if (Array.isArray(v) && v.every((x) => scalar(x) !== null)) {
    const dates = v.length === 2 && v.every((x) => typeof x === 'string' && /^\d{4}-\d\d-\d\d$/.test(x));
    out.push([key, v.map(scalar).join(dates ? ' → ' : ', ')]);
  } else if (v && typeof v === 'object' && !Array.isArray(v)) {
    for (const [k, x] of Object.entries(v)) flatten(`${key}.${k}`, x, out);
  } else {
    out.push([key, JSON.stringify(v)]);
  }
}

/** The candidate file's settings, in file order, nested objects as dotted keys. */
export function candidateConfig(c: Candidate): [string, string][] {
  const out: [string, string][] = [];
  for (const [k, v] of Object.entries(c)) if (!NOT_CONFIG.has(k)) flatten(k, v, out);
  return out;
}

export interface TrialListRow {
  id: string;
  name: string;
  href: string;
  engine: string;
  status: Trial['status'];
  estimated: boolean;
  days: string;
  pnl: string;
  ret: string;
  tone: Trend;
  vsBtc: string;
  vsBtcTone: Trend;
  maxDrawdown: string;
}

/** One row of the trials table; dashes before the first completed day. */
export function trialListRow(t: Trial): TrialListRow {
  const results = hasResults(t);
  const p = pnl(t);
  const excess = excessReturn(t);
  return {
    id: t.id,
    name: t.name,
    href: `/trials/${encodeURIComponent(t.id)}`,
    engine: engineLabel(t.engine),
    status: t.status,
    estimated: t.estimated,
    days: `${daysElapsed(t)} of ${t.planned_days}`,
    pnl: results ? money(p, { signed: true }) : DASH,
    ret: results ? pct(returnPct(t)) : DASH,
    tone: results ? trend(p) : 'flat',
    vsBtc: pct(excess),
    vsBtcTone: tone(excess),
    maxDrawdown: results ? pct(maxDrawdown(t), { signed: false }) : DASH,
  };
}
