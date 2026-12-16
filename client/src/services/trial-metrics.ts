/**
 * What the client computes from a trial itself, ported from velez-agent's `PaperTrial` model:
 * P&L, return against start capital and against the benchmark, max drawdown, days elapsed.
 */
import type { Trial } from '../../../contract/types.ts';

type Series = Pick<Trial, 'equity'>;
const values = (t: Series) => t.equity.map(([, v]) => v);

/** A trial has results once it has two marks (the start and one complete day). */
export const hasResults = (t: Series): boolean => t.equity.length >= 2;

export const startCapital = (t: Pick<Trial, 'equity' | 'start_capital'>): number =>
  t.equity[0]?.[1] ?? t.start_capital;

export const lastEquity = (t: Pick<Trial, 'equity' | 'start_capital'>): number =>
  t.equity.at(-1)?.[1] ?? startCapital(t);

export const pnl = (t: Pick<Trial, 'equity' | 'start_capital'>): number => lastEquity(t) - startCapital(t);

/** Return as a fraction of start capital. */
export function returnPct(t: Pick<Trial, 'equity' | 'start_capital'>): number {
  const capital = startCapital(t);
  return capital > 0 ? pnl(t) / capital : 0;
}

/** The benchmark's return from its first to its last point, or null with fewer than two. */
export function benchmarkReturnPct(t: Pick<Trial, 'benchmark'>): number | null {
  const eq = t.benchmark?.equity ?? [];
  if (eq.length < 2) return null;
  const a = eq[0][1];
  const b = eq[eq.length - 1][1];
  return a > 0 ? b / a - 1 : null;
}

/** Trial return minus benchmark return, or null without both. */
export function excessReturn(t: Pick<Trial, 'equity' | 'start_capital' | 'benchmark'>): number | null {
  const b = benchmarkReturnPct(t);
  return b === null || !hasResults(t) ? null : returnPct(t) - b;
}

/** Completed trial days so far (the first equity mark is the day before the trial starts). */
export const daysElapsed = (t: Series): number => Math.max(t.equity.length - 1, 0);

export const lastMarkDate = (t: Series): string | null => t.equity.at(-1)?.[0] ?? null;

/** Deepest peak-to-trough fall of the equity curve, as a positive fraction. */
export function maxDrawdown(t: Series): number {
  let peak = -Infinity;
  let dd = 0;
  for (const v of values(t)) {
    peak = Math.max(peak, v);
    if (peak > 0) dd = Math.max(dd, 1 - v / peak);
  }
  return dd;
}

/** `flat / cash`, the side of a single position, or `N legs`. */
export function positionLabel(t: Pick<Trial, 'open_positions'>): string {
  const open = t.open_positions;
  if (open.length === 0) return 'flat / cash';
  if (open.length === 1) return open[0].side;
  return `${open.length} legs`;
}

const ENGINE_LABELS: Record<string, string> = {
  carry: 'Carry · market-neutral',
  velez_gate: 'Velez agent',
  trend: 'Trend',
};

export const engineLabel = (engine: string): string => ENGINE_LABELS[engine] ?? engine;

export interface Portfolio {
  trials: number;
  withResults: number;
  waiting: number;
  /** Summed P&L of the trials with results; null when none has. */
  pnl: number | null;
  /** Summed start capital of the trials with results. */
  capital: number;
  returnPct: number | null;
  openPositions: number;
  trialsInPosition: number;
}

/** Totals for the KPI row. */
export function portfolio(trials: Trial[]): Portfolio {
  const done = trials.filter(hasResults);
  const total = done.reduce((s, t) => s + pnl(t), 0);
  const capital = done.reduce((s, t) => s + startCapital(t), 0);
  return {
    trials: trials.length,
    withResults: done.length,
    waiting: trials.filter((t) => t.status === 'waiting').length,
    pnl: done.length ? total : null,
    capital,
    returnPct: done.length && capital > 0 ? total / capital : null,
    openPositions: trials.reduce((s, t) => s + t.open_positions.length, 0),
    trialsInPosition: trials.filter((t) => t.open_positions.length > 0).length,
  };
}
