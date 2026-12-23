/**
 * The event log page as plain data: merging pages from the API with live events from the
 * stream, filtering by trial and kind, and the paging cursor.
 */
import type { Event } from '../../../contract/types.ts';

export const EVENT_KINDS: Event['kind'][] = [
  'trial_started',
  'day_closed',
  'position_opened',
  'position_closed',
  'data_late',
  'funding_published',
  'halted',
  'resumed',
  'error',
];

/** `Day closed` for `day_closed`. */
export function kindLabel(kind: string): string {
  const s = kind.replace(/_/g, ' ');
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function kindOptions(): { value: string; label: string }[] {
  return EVENT_KINDS.map((value) => ({ value, label: kindLabel(value) }));
}

type Kind = Event['kind'];

/**
 * Every kind the server logs, grouped by who decided it, for the kind filter. The seed trials'
 * kinds come last: they were the whole log before the fund wrote its own decisions (issue #10).
 */
export const KIND_GROUPS: { label: string; kinds: { value: Kind; label: string }[] }[] = [
  {
    label: 'Fund and floors',
    kinds: (['strategy_joined', 'strategy_ranked', 'strategy_probation', 'strategy_retired', 'rebalanced',
      'risk_call', 'capital_split', 'gate_tuned'] as Kind[]).map((value) => ({ value, label: kindLabel(value) })),
  },
  {
    label: 'CEO: alerts, directives and risk',
    kinds: (['alert_raised', 'alert_cleared', 'directive_breach', 'directive_cleared', 'risk_breach',
      'risk_cleared', 'settings_changed'] as Kind[]).map((value) => ({ value, label: kindLabel(value) })),
  },
  { label: 'Seed trials', kinds: kindOptions() as { value: Kind; label: string }[] },
];

/** One event per seq, newest first. */
export function mergeEvents(...lists: Event[][]): Event[] {
  const bySeq = new Map<number, Event>();
  for (const list of lists) for (const e of list) if (!bySeq.has(e.seq)) bySeq.set(e.seq, e);
  return [...bySeq.values()].sort((a, b) => b.seq - a.seq);
}

/** The trial filter value for events that belong to no trial. */
export const NO_TRIAL = 'none';

export interface EventFilter {
  /** A trial id, {@link NO_TRIAL}, or empty for every event. */
  trial?: string;
  /** An event kind, or empty for every kind. */
  kind?: string;
}

export function filterEvents(events: Event[], { trial = '', kind = '' }: EventFilter): Event[] {
  return events.filter(
    (e) =>
      (!trial || (trial === NO_TRIAL ? e.trial_id === null : e.trial_id === trial)) && (!kind || e.kind === kind)
  );
}

/** A full page means the server may hold older events. */
export const hasOlder = (page: Event[], limit: number): boolean => page.length >= limit;

/** The paging cursor: the smallest seq loaded. */
export function oldestSeq(events: Event[]): number | null {
  return events.length ? Math.min(...events.map((e) => e.seq)) : null;
}

/** Events from the stream newer than `since` (the newest seq of the first page loaded). */
export function liveSince(streamEvents: Event[], since: number | null): Event[] {
  return since === null ? [] : streamEvents.filter((e) => e.seq > since);
}
