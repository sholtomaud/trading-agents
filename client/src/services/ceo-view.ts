/** The CEO headline as display values: indicator tiles, open alerts, one line per floor. */
import type { Alert, DirectiveState, FloorSummary, Indicator } from '../../../contract/types.ts';
import { money, trend } from './format.ts';
import { ddText, pctPoints } from './pool-view.ts';

export type Status = Indicator['status'];
const STATUSES: Status[] = ['ok', 'warn', 'critical', 'unknown'];

const STATUS_LABELS: Record<Status, string> = {
  ok: 'On track',
  warn: 'Watch',
  critical: 'Critical',
  unknown: 'Unknown',
};

/** A word for the status, shown beside its colour. */
export function statusLabel(s: Status): string {
  return STATUS_LABELS[s] ?? 'Unknown';
}

export interface TrendView {
  arrow: string;
  /** good: moved the better way; bad: the worse way. */
  tone: 'good' | 'bad' | 'neutral';
  text: string;
}

export function trendView(t: Indicator['trend'], better: Indicator['better']): TrendView {
  if (t === null || t === undefined) return { arrow: '', tone: 'neutral', text: 'no previous day to compare' };
  if (t === 'flat') return { arrow: '→', tone: 'neutral', text: 'unchanged since the previous day' };
  const good = t === better;
  return {
    arrow: t === 'up' ? '↑' : '↓',
    tone: good ? 'good' : 'bad',
    text: `${t} since the previous day (${good ? 'better' : 'worse'})`,
  };
}

export interface IndicatorView {
  key: Indicator['key'];
  label: string;
  valueText: string;
  detail: string;
  status: Status;
  statusLabel: string;
  trend: TrendView;
  paper: boolean;
  glossary: string;
  link: string;
}

export function indicatorView(i: Indicator): IndicatorView {
  const status = STATUSES.includes(i.status) ? i.status : 'unknown';
  return {
    key: i.key,
    label: i.label,
    valueText: i.value_text.trim() || 'unknown',
    detail: i.detail.trim() || (status === 'unknown' ? 'The server gave no reason.' : ''),
    status,
    statusLabel: i.status_text?.trim() || statusLabel(status),
    trend: trendView(i.trend, i.better),
    paper: i.paper,
    glossary: i.glossary,
    link: i.link,
  };
}

/** Open alerts, critical first, then newest first. */
export function openAlerts(alerts: Alert[]): Alert[] {
  return alerts
    .filter((a) => a.cleared_at === null)
    .sort((a, b) => {
      const lv = Number(b.level === 'critical') - Number(a.level === 'critical');
      return lv || (a.ts < b.ts ? 1 : a.ts > b.ts ? -1 : 0);
    });
}

/** True when a critical alert is open: the algedonic channel. */
export const hasCritical = (alerts: Alert[]) => alerts.some((a) => a.level === 'critical' && a.cleared_at === null);

export interface FloorLine {
  id: string;
  name: string;
  href: string;
  rank: string;
  equity: string;
  ret: string;
  tone: 'up' | 'down' | 'flat';
  drawdown: string;
  days: string;
}

export function floorLine(f: FloorSummary): FloorLine {
  const r = f.forward.return_pct;
  return {
    id: f.id,
    name: f.name,
    href: `/floors/${encodeURIComponent(f.id)}`,
    rank: f.rank === null ? 'unranked' : `#${f.rank}`,
    equity: money(f.equity_now),
    ret: pctPoints(r),
    tone: trend(r, 0.005),
    drawdown: ddText(f.forward.max_drawdown),
    days: f.forward.days ? `${f.forward.days} forward days` : 'no forward day yet',
  };
}

export function activeDirectiveCount(s: DirectiveState): { active: number; enforced: number; openBreaches: number } {
  const active = s.directives.filter((d) => d.active);
  return {
    active: active.length,
    enforced: active.filter((d) => d.enforced).length,
    openBreaches: s.breaches.filter((b) => b.cleared_at === null).length,
  };
}

/** What a CEO page shows instead of data: 503 (treasury not running), 404 or no server. */
export function ceoMessage(state: 'starting' | 'missing' | 'offline', what: string): { title: string; text: string } {
  if (state === 'starting') {
    return {
      title: 'The treasury is not running yet',
      text: `The server answered that the treasury is not running, so there is no ${what} to show yet. This page fills in by itself when it is ready.`,
    };
  }
  if (state === 'missing') {
    return { title: `No ${what} on this server`, text: `This server does not offer the ${what} yet (HTTP 404). It may be an older version.` };
  }
  return { title: 'Server unreachable', text: 'Could not reach the agent server. Retrying…' };
}
