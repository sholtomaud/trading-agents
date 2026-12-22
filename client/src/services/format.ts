/**
 * Display formatting for money, percentages and dates. Ported from velez-agent's HomeStyle
 * (`money`, `pct`, `signed`). Every date is shown in UTC, as the schema stores it.
 */

const MINUS = '−';
const DASH = '—';

const grouped = (decimals: number) =>
  new Intl.NumberFormat('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
    useGrouping: true,
  });
const formatters = new Map<number, Intl.NumberFormat>();
function number(v: number, decimals: number): string {
  let f = formatters.get(decimals);
  if (!f) formatters.set(decimals, (f = grouped(decimals)));
  return f.format(v);
}

const missing = (v: number | null | undefined): v is null | undefined =>
  v === null || v === undefined || Number.isNaN(v);

export interface MoneyOptions {
  /** Prefix positive amounts with `+`. An amount that rounds to zero has no sign. */
  signed?: boolean;
  /** Digits after the point (default 0: whole dollars). */
  decimals?: number;
}

/** `$10,246`, `+$246`, `−$19`; `—` for a missing value. */
export function money(v: number | null | undefined, { signed = false, decimals = 0 }: MoneyOptions = {}): string {
  if (missing(v)) return DASH;
  const magnitude = number(Math.abs(v), decimals);
  if (Number(magnitude.replace(/,/g, '')) === 0) return '$' + magnitude;
  if (v < 0) return MINUS + '$' + magnitude;
  return (signed ? '+$' : '$') + magnitude;
}

/** A price with cents and no sign, for the ticker and entry prices: `$48,240.18`. */
export function price(v: number | null | undefined): string {
  return money(v, { decimals: 2 });
}

/**
 * A fraction as a percentage with two decimals: `+2.46%`, `−0.19%`. Unsigned shows the
 * magnitude only (drawdowns). A value that rounds to zero is `+0.00%`.
 */
export function pct(v: number | null | undefined, { signed = true }: { signed?: boolean } = {}): string {
  if (missing(v)) return DASH;
  const s = (Math.abs(v) * 100).toFixed(2) + '%';
  if (!signed) return s;
  return v < 0 && s !== '0.00%' ? MINUS + s : '+' + s;
}

export type Trend = 'up' | 'down' | 'flat';

/** Colour class for a signed number; within `deadBand` of zero is flat (default half a cent). */
export function trend(v: number | null | undefined, deadBand = 0.005): Trend {
  if (missing(v)) return 'flat';
  return v > deadBand ? 'up' : v < -deadBand ? 'down' : 'flat';
}

const HTML_ESCAPES: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
};

/** Escapes text for use in markup and attribute values. */
export function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (c) => HTML_ESCAPES[c]);
}

const eventTime = new Intl.DateTimeFormat('en-US', {
  timeZone: 'UTC',
  month: 'short',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
});

/** `Dec 13 07:00` (UTC). Text that is not a time is returned as it is. */
export function formatEventTime(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  const parts = Object.fromEntries(eventTime.formatToParts(d).map((p) => [p.type, p.value]));
  return `${parts.month} ${parts.day} ${parts.hour}:${parts.minute}`;
}

const longDate = new Intl.DateTimeFormat('en-US', {
  timeZone: 'UTC',
  weekday: 'long',
  year: 'numeric',
  month: 'long',
  day: 'numeric',
});

/** `Wednesday, December 16, 2026` (UTC). */
export function formatLongDate(ms: number): string {
  return longDate.format(ms);
}

/** A clause from the server as a sentence: capital first letter, one full stop. */
export const sentence = (s: string) => `${s.charAt(0).toUpperCase()}${s.slice(1).replace(/\.$/, '')}.`;
