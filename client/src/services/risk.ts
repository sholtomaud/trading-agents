/**
 * Risk figures computed from a trial's daily marks and open positions: drawdown, daily returns,
 * a historical VaR (only with enough days), exposure and fees. Nothing here is estimated or
 * invented; every number comes from the marks the vendored engines produced.
 */
import type { Trial } from '../../../contract/types.ts';
import { hasResults, lastEquity, maxDrawdown, startCapital } from './trial-metrics.ts';

type Marks = [string, number][];

/** Each mark against the running peak: `v / peak − 1` (zero or below). */
export function drawdownSeries(equity: Marks): Marks {
  let peak = -Infinity;
  return equity.map(([d, v]) => {
    peak = Math.max(peak, v);
    return [d, peak > 0 ? v / peak - 1 : 0];
  });
}

/** How far the last mark sits below the peak so far, as a positive fraction. */
export function currentDrawdown(t: Pick<Trial, 'equity'>): number {
  const last = drawdownSeries(t.equity).at(-1);
  return last ? -last[1] + 0 : 0;
}

/** Mark-to-mark returns. */
export function dailyReturns(equity: Marks): number[] {
  const out: number[] = [];
  for (let i = 1; i < equity.length; i++) {
    const prev = equity[i - 1][1];
    if (prev > 0) out.push(equity[i][1] / prev - 1);
  }
  return out;
}

/** The largest one-day fall (or smallest gain) and the date it was marked. */
export function worstDay(equity: Marks): { date: string; ret: number } | null {
  let worst: { date: string; ret: number } | null = null;
  for (let i = 1; i < equity.length; i++) {
    const prev = equity[i - 1][1];
    if (prev <= 0) continue;
    const ret = equity[i][1] / prev - 1;
    if (!worst || ret < worst.ret) worst = { date: equity[i][0], ret };
  }
  return worst;
}

/** Daily returns a historical VaR needs before it is shown. */
export const VAR_MIN_DAYS = 20;

export interface VaR {
  /** One-day loss not exceeded on `confidence` of the days, as a positive fraction. */
  loss: number;
  confidence: number;
  /** Daily returns it is based on. */
  days: number;
}

/**
 * One-day historical VaR: the loss at the `(1 − confidence)` quantile of the daily returns
 * (the ⌊n·(1 − confidence)⌋-th worst, counting from 0). Null with fewer than `minDays` returns.
 */
export function historicalVaR(
  returns: number[],
  { confidence = 0.95, minDays = VAR_MIN_DAYS }: { confidence?: number; minDays?: number } = {}
): VaR | null {
  if (returns.length < minDays || returns.length === 0) return null;
  const sorted = returns.slice().sort((a, b) => a - b);
  const i = Math.min(Math.floor(returns.length * (1 - confidence) + 1e-9), sorted.length - 1);
  return { loss: Math.max(0, -sorted[i]) + 0, confidence, days: returns.length };
}

export interface Exposure {
  /** Summed notional of the open positions, as the engines record it. */
  notional: number;
  equity: number;
  /** Notional over equity; null without equity. */
  ratio: number | null;
}

export function exposure(t: Pick<Trial, 'open_positions' | 'equity' | 'start_capital'>): Exposure {
  const notional = t.open_positions.reduce((s, p) => s + p.notional, 0);
  const equity = lastEquity(t);
  return { notional, equity, ratio: equity > 0 ? notional / equity : null };
}

/** Fees paid as a fraction of start capital. */
export function feesPct(t: Pick<Trial, 'fees_paid' | 'equity' | 'start_capital'>): number {
  const capital = startCapital(t);
  return capital > 0 ? t.fees_paid / capital : 0;
}

export interface RiskOverview {
  trials: number;
  withResults: number;
  capital: number;
  equity: number;
  fees: number;
  feesPct: number;
  notional: number;
  ratio: number | null;
  /** The trial with the deepest max drawdown so far; null when none has results. */
  deepest: { id: string; name: string; maxDrawdown: number } | null;
  /** Names of the trials whose marks use estimated funding. */
  estimated: string[];
}

export function riskOverview(trials: Trial[]): RiskOverview {
  const capital = trials.reduce((s, t) => s + startCapital(t), 0);
  const equity = trials.reduce((s, t) => s + lastEquity(t), 0);
  const fees = trials.reduce((s, t) => s + t.fees_paid, 0);
  const notional = trials.reduce((s, t) => s + exposure(t).notional, 0);
  let deepest: RiskOverview['deepest'] = null;
  for (const t of trials.filter(hasResults)) {
    const dd = maxDrawdown(t);
    if (!deepest || dd > deepest.maxDrawdown) deepest = { id: t.id, name: t.name, maxDrawdown: dd };
  }
  return {
    trials: trials.length,
    withResults: trials.filter(hasResults).length,
    capital,
    equity,
    fees,
    feesPct: capital > 0 ? fees / capital : 0,
    notional,
    ratio: equity > 0 ? notional / equity : null,
    deepest,
    estimated: trials.filter((t) => t.estimated).map((t) => t.name),
  };
}
