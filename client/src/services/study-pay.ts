/** "Can the fund pay you?" on a study's page, from GET /api/studies/{id}/pay (docs/simulations.md). Simulated money. */
import type { StudyPay } from '../../../contract/types.ts';
import { money } from './format.ts';

const SIGNS: Record<string, string> = { USD: '$', AUD: 'A$', NZD: 'NZ$', CAD: 'C$', GBP: '£', EUR: '€' };
const local = (p: StudyPay, v: number) => `${SIGNS[p.currency] ?? `${p.currency} `}${Math.round(v).toLocaleString('en-US')}`;
const short = (text: string) => text.replace(/,000$/, 'k');
/** Three figures are plenty for an estimate: $1,234,567 is $1,230,000. */
const rough = (v: number) => money(Number(v.toPrecision(3)));
/** In the table, which has to fit a phone: $20k, $1.43M. */
function brief(v: number): string {
  const x = Number(v.toPrecision(3));
  return x >= 1e6 ? `$${x / 1e6}M` : x >= 1000 ? `$${x / 1000}k` : `$${x}`;
}

export interface PayCell {
  text: string;
  /** At least 9 funds in 10 could. */
  good: boolean;
}

export interface PayRow {
  label: string;
  cells: PayCell[];
  total: boolean;
}

/** The answer first: the money a typical fund needs, or that no amount is enough. */
export function payAnswer(p: StudyPay): string {
  const full = p.steps.at(-1)!;
  const gain = p.yearly_gain ?? 0;
  if (full.needed === null) {
    const did = Math.abs(gain) < 0.0005 ? 'made nothing' : `lost ${(Math.abs(gain) * 100).toFixed(1)}%`;
    return `Not yet, however much you invest. In the typical simulated fund, trading ${did} over a year before any costs, so it can’t cover hosting. The agents have to trade better first.`;
  }
  return `The typical simulated fund made ${(gain * 100).toFixed(1)}% in a year before costs. At that rate, hosting needs ${rough(p.steps[0].needed!)} invested, and your full pay needs ${rough(full.needed)}.`;
}

/** Column headings: hosting alone, then each step of pay after tax. */
export function paySteps(p: StudyPay): string[] {
  return p.steps.map((s) => (s.after_tax ? short(local(p, s.after_tax)) : 'Hosting'));
}

function share(n: number, of: number): string {
  const x = (100 * n) / of;
  if (n > 0 && x < 1) return '<1%';
  return n < of && x > 99 ? '>99%' : `${Math.round(x)}%`;
}

export function payRows(p: StudyPay): PayRow[] {
  const rows = p.rows.map((r): PayRow => ({
    label: brief(r.invested),
    cells: r.funds.map((n) => ({ text: share(n, p.funds), good: n >= 0.9 * p.funds })),
    total: false,
  }));
  if (p.steps.some((s) => s.needed === null)) return rows;
  return [...rows, { label: 'Typical fund needs', cells: p.steps.map((s) => ({ text: brief(s.needed!), good: false })), total: true }];
}

export function payRule(p: StudyPay): string {
  const full = p.steps.at(-1)!;
  const rate = p.currency === 'USD' ? '' : `, ${money(full.monthly_usd)} a month in US dollars`;
  return `Each number is the share of funds that could pay you that much after ${p.days} days. Hosting comes first, and you start on no pay. Each month, pay goes up one step if the profit covers ${p.reserve_months} months of hosting and the new pay, and down if it can’t cover the next month. ${local(p, full.after_tax)} after tax is about ${local(p, full.before_tax)} before tax${rate}.`;
}
