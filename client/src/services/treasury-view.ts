/** The treasury as display values: reserve coverage, cost lines and the daily cash flow. */
import type { CashFlowPoint, CostLine } from '../../../contract/types.ts';
import { money } from './format.ts';
import { pctPoints } from './pool-view.ts';

export interface Coverage {
  /** liquid ÷ reserve required; null when no reserve is required. */
  ratio: number | null;
  /** The bar's fill, 0..1. */
  fill: number;
  text: string;
  status: 'ok' | 'warn' | 'critical' | 'unknown';
}

/** Below this multiple of the reserve the margin is thin. */
const THIN_MARGIN = 1.2;

export function reserveCoverage(liquid: number, required: number): Coverage {
  if (!(required > 0)) {
    return { ratio: null, fill: 0, text: 'No reserve is required (no solvency directive or no costs)', status: 'unknown' };
  }
  const ratio = liquid / required;
  return {
    ratio,
    fill: Math.min(1, Math.max(0, ratio)),
    text: `${ratio.toFixed(2)}× the reserve`,
    status: ratio < 1 ? 'critical' : ratio < THIN_MARGIN ? 'warn' : 'ok',
  };
}

const KIND_LABELS: Record<CostLine['kind'], string> = {
  hosting: 'Hosting',
  salary: 'Salary',
  tokens: 'LLM tokens',
  compute: 'Compute',
  exchange_fees: 'Exchange fees',
  funding: 'Funding',
  tax_provision: 'Tax provision',
  other: 'Other',
};
export const costKindLabel = (k: string) => KIND_LABELS[k as CostLine['kind']] ?? k;

const SOURCE_LABELS: Record<CostLine['source'], string> = {
  config: 'configured',
  metered: 'metered',
  trades: 'from trades',
  estimate: 'estimate',
};
export const costSourceLabel = (s: string) => SOURCE_LABELS[s as CostLine['source']] ?? s;

export function costRatioText(v: number | null): string {
  return v === null ? 'unknown' : `${(v * 100).toFixed(2)}% of NAV a year`;
}

export function breakevenText(v: number | null): string {
  return v === null ? 'unknown' : `${pctPoints(v)} a year`;
}

export interface CostRow {
  kind: string;
  label: string;
  monthly: string;
  last30: string;
  source: string;
}

export function costRows(costs: CostLine[]): { rows: CostRow[]; total: { monthly: string; last30: string } } {
  const rows = costs
    .slice()
    .sort((a, b) => b.monthly - a.monthly)
    .map((c) => ({
      kind: costKindLabel(c.kind),
      label: c.label,
      monthly: money(c.monthly),
      last30: money(c.last_30d),
      source: costSourceLabel(c.source),
    }));
  const sum = (f: (c: CostLine) => number) => costs.reduce((s, c) => s + f(c), 0);
  return { rows, total: { monthly: money(sum((c) => c.monthly)), last30: money(sum((c) => c.last_30d)) } };
}

type Points = [string, number][];

export function cashFlowSeries(points: CashFlowPoint[]): { income: Points; costs: Points; net: Points } {
  const sorted = points.map((p) => ({ ...p, date: p.date.slice(0, 10) })).sort((a, b) => (a.date < b.date ? -1 : 1));
  return {
    income: sorted.map((p) => [p.date, p.income]),
    costs: sorted.map((p) => [p.date, p.costs]),
    net: sorted.map((p) => [p.date, p.net]),
  };
}
