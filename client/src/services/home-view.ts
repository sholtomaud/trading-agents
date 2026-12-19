/**
 * What the Home page shows, as plain data: the KPI row, day progress, open position rows,
 * recent activity and the header's ticker and connection labels. Components only render these.
 */
import type { Event, PriceData, Status, Trial } from '../../../contract/types.ts';
import { money, pct, price, trend, type Trend } from './format.ts';
import { daysElapsed, hasResults, lastMarkDate, portfolio } from './trial-metrics.ts';
import type { Connection } from './stream-client.ts';

export interface Kpi {
  label: string;
  value: string;
  sub: string;
  tone: Trend;
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

export function kpis(trials: Trial[], status: Status | null): Kpi[] {
  const p = portfolio(trials);
  const pnl: Kpi =
    p.pnl === null
      ? { label: 'Paper P&L', value: '—', sub: 'no completed day yet', tone: 'flat' }
      : {
          label: 'Paper P&L',
          value: money(p.pnl, { signed: true }),
          sub: `${pct(p.returnPct)} on ${money(p.capital)} paper capital`,
          tone: trend(p.pnl),
        };
  const running: Kpi = {
    label: 'Trials running',
    value: String(p.trials),
    sub: p.waiting > 0 ? `${p.waiting} waiting for first full day` : 'real Binance data, after freeze',
    tone: 'flat',
  };
  const open: Kpi = {
    label: 'Open paper positions',
    value: String(p.openPositions),
    sub: p.openPositions ? `across ${plural(p.trialsInPosition, 'trial')}` : 'all trials flat or in cash',
    tone: 'flat',
  };
  const asOf: Kpi = {
    label: 'Data as of',
    value: status?.data_as_of ?? '—',
    sub: status ? `feed ${status.feed}` : 'no status yet',
    tone: 'flat',
  };
  return [pnl, running, open, asOf];
}

export function dayProgress(t: Pick<Trial, 'equity' | 'planned_days'>): { label: string; fraction: number } {
  const days = daysElapsed(t);
  const fraction = t.planned_days > 0 ? Math.min(days / t.planned_days, 1) : 0;
  return { label: `Day ${days} of ${t.planned_days}`, fraction };
}

export interface PositionRow {
  key: string;
  trial: string;
  detail: string;
  side: string;
  tone: Trend;
}

export function positionRows(trials: Trial[]): PositionRow[] {
  return trials.flatMap((t) =>
    t.open_positions.map((p) => ({
      key: `${t.id}:${p.index}`,
      trial: t.name,
      detail: `${p.symbol} · entry ${money(p.entry_price)} · ${money(p.notional)} notional`,
      side: p.side,
      tone: (p.side.startsWith('short') ? 'down' : 'up') as Trend,
    }))
  );
}

/** Newest first, at most `limit`. */
export function recentActivity(events: Event[], limit = 8): Event[] {
  return events
    .slice()
    .sort((a, b) => b.seq - a.seq)
    .slice(0, limit);
}

export function tickerPrice(prices: Record<string, PriceData>, symbol: string): string {
  const p = prices[symbol];
  return p ? price(p.close) : '—';
}

export function connectionLabel(connection: Connection, retryInMs: number | null): string {
  if (connection === 'live') return 'Live';
  if (connection === 'connecting') return 'Connecting';
  return retryInMs === null ? 'Offline' : `Offline · retry in ${Math.round(retryInMs / 1000)} s`;
}

export function markedToLine(trials: Trial[]): string {
  if (!trials.length) return '';
  const dates = trials.filter(hasResults).map(lastMarkDate).filter((d): d is string => d !== null);
  if (!dates.length) return 'waiting for the first complete day';
  return `paper trials marked to the close of ${dates.sort().at(-1)}`;
}
