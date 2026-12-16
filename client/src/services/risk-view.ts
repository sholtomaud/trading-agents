/**
 * What the Risk page shows, as plain data: the summary tiles and each trial's figures.
 */
import type { Trial } from '../../../contract/types.ts';
import { shortDate } from './chart-scale.ts';
import { money, pct } from './format.ts';
import type { Kpi } from './home-view.ts';
import {
  currentDrawdown,
  dailyReturns,
  exposure,
  feesPct,
  historicalVaR,
  riskOverview,
  VAR_MIN_DAYS,
  worstDay,
} from './risk.ts';
import { hasResults, maxDrawdown } from './trial-metrics.ts';

/** `1.59×`; `—` without equity. */
export const multiple = (ratio: number | null): string => (ratio === null ? '—' : `${ratio.toFixed(2)}×`);

const unsigned = (v: number) => pct(v, { signed: false });

export function riskKpis(trials: Trial[]): Kpi[] {
  const o = riskOverview(trials);
  return [
    o.deepest
      ? { label: 'Deepest drawdown', value: unsigned(o.deepest.maxDrawdown), sub: o.deepest.name, tone: 'flat' }
      : { label: 'Deepest drawdown', value: '—', sub: 'no completed day yet', tone: 'flat' },
    {
      label: 'Open notional',
      value: money(o.notional),
      sub: `${multiple(o.ratio)} of ${money(o.equity)} equity`,
      tone: 'flat',
    },
    {
      label: 'Fees paid',
      value: money(o.fees, { decimals: 2 }),
      sub: `${unsigned(o.feesPct)} of ${money(o.capital)} capital`,
      tone: 'flat',
    },
    o.estimated.length
      ? { label: 'Funding', value: `${o.estimated.length} estimated`, sub: o.estimated.join(', '), tone: 'flat' }
      : { label: 'Funding', value: 'none estimated', sub: 'every mark uses published funding', tone: 'flat' },
  ];
}

export interface RiskStat {
  label: string;
  value: string;
  sub: string;
}

/** A trial's risk figures; null before its first completed day. */
export function trialRiskStats(t: Trial): RiskStat[] | null {
  if (!hasResults(t)) return null;
  const returns = dailyReturns(t.equity);
  const worst = worstDay(t.equity);
  const v = historicalVaR(returns);
  const peak = Math.max(...t.equity.map(([, x]) => x));
  const e = exposure(t);
  const stats: RiskStat[] = [
    { label: 'Current drawdown', value: unsigned(currentDrawdown(t)), sub: `below the peak of ${money(peak)}` },
    { label: 'Max drawdown', value: unsigned(maxDrawdown(t)), sub: `since ${t.equity[0][0]}` },
    {
      label: 'Worst day',
      value: worst && worst.ret < 0 ? `${pct(worst.ret)} on ${shortDate(worst.date)}` : 'no down day',
      sub: `of ${returns.length} daily return${returns.length === 1 ? '' : 's'}`,
    },
    v
      ? { label: '1-day VaR (95%)', value: unsigned(v.loss), sub: `historical, from ${v.days} daily returns` }
      : { label: '1-day VaR (95%)', value: '—', sub: `needs ${VAR_MIN_DAYS} daily returns, has ${returns.length}` },
    { label: 'Open notional', value: money(e.notional), sub: `${multiple(e.ratio)} equity` },
    { label: 'Fees paid', value: money(t.fees_paid, { decimals: 2 }), sub: `${unsigned(feesPct(t))} of capital` },
  ];
  if (t.engine === 'carry') {
    stats.push(
      t.estimated
        ? { label: 'Funding', value: 'estimated', sub: 'until Binance publishes the month' }
        : { label: 'Funding', value: 'published', sub: 'from Binance funding files' }
    );
  }
  return stats;
}
