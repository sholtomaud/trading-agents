/** The runway forecast as display values: the summary in words, the capital band and the history. */
import type { RunwayForecast } from '../../../contract/types.ts';

type Points = [string, number][];

/** `YYYY-MM-DD` `months` calendar months after `iso`'s date, clamped to the month's last day. */
export function addMonths(iso: string, months: number): string {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number);
  const total = m - 1 + months;
  const year = y + Math.floor(total / 12);
  const month = ((total % 12) + 12) % 12;
  const last = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  const day = Math.min(d, last);
  return `${year}-${String(month + 1).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

/** `14.2 months`; null means the path outlives the horizon. */
export function monthsText(v: number | null, horizon: number): string {
  if (v === null) return `beyond ${horizon} months`;
  const s = v.toFixed(1);
  return `${s} ${s === '1.0' ? 'month' : 'months'}`;
}

/** A probability as a whole percent; a small non-zero chance never reads as 0%. */
export function pCloseText(p: number): string {
  if (p > 0 && p < 0.005) return 'under 1%';
  return `${Math.round(p * 100)}%`;
}

const count = new Intl.NumberFormat('en-US');
const plural = (n: number, one: string, many: string) => `${count.format(n)} ${n === 1 ? one : many}`;

export interface RunwaySummary {
  median: string;
  band: string;
  pClose: string;
  evidence: string;
  prior: string;
  note: string;
  runAt: string;
}

export function runwaySummary(f: RunwayForecast): RunwaySummary {
  const h = f.horizon_months;
  return {
    median: monthsText(f.median_months, h),
    band: `${monthsText(f.p10_months, h)} to ${monthsText(f.p90_months, h)} (80% band)`,
    pClose: pCloseText(f.p_close_12m),
    evidence: `${plural(f.evidence_days, 'forward paper day', 'forward paper days')}, ${plural(f.paths, 'simulated path', 'simulated paths')}`,
    prior: f.prior,
    note: f.note,
    runAt: `${f.run_at.slice(0, 10)} ${f.run_at.slice(11, 16)} UTC`,
  };
}

/** Fund capital by calendar month from the run date: 10th, 50th and 90th percentile. */
export function bandSeries(f: RunwayForecast): { p10: Points; p50: Points; p90: Points } {
  const band = f.band.slice().sort((a, b) => a.month - b.month);
  const at = (m: number) => addMonths(f.run_at, m);
  return {
    p10: band.map((b) => [at(b.month), b.p10]),
    p50: band.map((b) => [at(b.month), b.p50]),
    p90: band.map((b) => [at(b.month), b.p90]),
  };
}

/**
 * How the median runway and P(close within 12 months) moved across nightly runs, oldest first,
 * one point per day. A median beyond the horizon is plotted at the horizon (`capped` says so).
 */
export function historySeries(latest: RunwayForecast | null, history: RunwayForecast[]): { median: Points; pClose: Points; capped: boolean } {
  const byDay = new Map<string, RunwayForecast>();
  for (const f of [...history, ...(latest ? [latest] : [])]) {
    const day = f.run_at.slice(0, 10);
    const prev = byDay.get(day);
    if (!prev || prev.run_at < f.run_at) byDay.set(day, f);
  }
  const days = [...byDay.keys()].sort();
  let capped = false;
  const median: Points = days.map((d) => {
    const f = byDay.get(d)!;
    if (f.median_months === null) capped = true;
    return [d, f.median_months ?? f.horizon_months];
  });
  return { median, pClose: days.map((d) => [d, byDay.get(d)!.p_close_12m]), capped };
}
