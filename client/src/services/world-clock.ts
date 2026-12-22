/**
 * The header's world clock: local time, UTC, and whether the key stock exchanges are in their
 * regular session, from the IANA time zones the browser knows (so daylight saving time is the
 * zone's, not ours). Regular weekday hours only: public holidays are not included. Pure: every
 * function takes the instant, so tests pass a fixed Date.
 */

export interface Session {
  /** Local wall-clock time, `HH:MM`, inclusive. */
  open: string;
  /** Local wall-clock time, `HH:MM`, exclusive. */
  close: string;
}

export interface Exchange {
  id: string;
  code: string;
  city: string;
  timeZone: string;
  /** Regular sessions on a weekday, in order; a gap between two is the lunch break. */
  sessions: Session[];
}

export const EXCHANGES: Exchange[] = [
  { id: 'nyse', code: 'NYSE', city: 'New York', timeZone: 'America/New_York', sessions: [{ open: '09:30', close: '16:00' }] },
  { id: 'lse', code: 'LSE', city: 'London', timeZone: 'Europe/London', sessions: [{ open: '08:00', close: '16:30' }] },
  { id: 'xetra', code: 'XETRA', city: 'Frankfurt', timeZone: 'Europe/Berlin', sessions: [{ open: '09:00', close: '17:30' }] },
  {
    id: 'tse',
    code: 'TSE',
    city: 'Tokyo',
    timeZone: 'Asia/Tokyo',
    sessions: [
      { open: '09:00', close: '11:30' },
      { open: '12:30', close: '15:30' },
    ],
  },
  {
    id: 'hkex',
    code: 'HKEX',
    city: 'Hong Kong',
    timeZone: 'Asia/Hong_Kong',
    sessions: [
      { open: '09:30', close: '12:00' },
      { open: '13:00', close: '16:00' },
    ],
  },
  { id: 'asx', code: 'ASX', city: 'Sydney', timeZone: 'Australia/Sydney', sessions: [{ open: '10:00', close: '16:00' }] },
];

export const HOURS_NOTE = 'Regular hours, holidays not included.';

export const CRYPTO = { code: 'Crypto', stateText: '24/7', title: 'Crypto trades around the clock, every day.' } as const;

export function exchange(id: string): Exchange {
  const e = EXCHANGES.find((x) => x.id === id);
  if (!e) throw new Error(`unknown exchange: ${id}`);
  return e;
}

export interface ZonedParts {
  /** 0 = Sunday ... 6 = Saturday, in the zone. */
  weekday: number;
  hour: number;
  minute: number;
  second: number;
}

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const formatters = new Map<string, Intl.DateTimeFormat>();

function formatter(timeZone: string): Intl.DateTimeFormat {
  let f = formatters.get(timeZone);
  if (!f) {
    f = new Intl.DateTimeFormat('en-US', {
      timeZone,
      weekday: 'short',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hourCycle: 'h23',
    });
    formatters.set(timeZone, f);
  }
  return f;
}

/** The wall clock in `timeZone` at `date`. */
export function zonedParts(date: Date, timeZone: string): ZonedParts {
  const p = Object.fromEntries(formatter(timeZone).formatToParts(date).map((x) => [x.type, x.value]));
  return {
    weekday: WEEKDAYS.indexOf(p.weekday),
    hour: Number(p.hour) % 24,
    minute: Number(p.minute),
    second: Number(p.second),
  };
}

const two = (n: number) => String(n).padStart(2, '0');

/** `09:30:05` (or `09:30` without seconds), 24-hour, in `timeZone`. */
export function clockText(date: Date, timeZone: string, seconds = true): string {
  const p = zonedParts(date, timeZone);
  return `${two(p.hour)}:${two(p.minute)}` + (seconds ? `:${two(p.second)}` : '');
}

/** `09:00–11:30, 12:30–15:30 local`. */
export function sessionText(e: Exchange): string {
  return e.sessions.map((s) => `${s.open}–${s.close}`).join(', ') + ' local';
}

export type MarketState = 'open' | 'lunch' | 'closed';

export interface MarketStatus {
  state: MarketState;
  reason: 'session' | 'lunch' | 'before_open' | 'after_close' | 'weekend';
  /** Local `HH:MM`. */
  localTime: string;
  /** When it opens next on this day, or reopens after lunch (local `HH:MM`); null otherwise. */
  nextOpen: string | null;
}

const minutes = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));

export function marketStatus(e: Exchange, date: Date): MarketStatus {
  const p = zonedParts(date, e.timeZone);
  const localTime = `${two(p.hour)}:${two(p.minute)}`;
  if (p.weekday === 0 || p.weekday === 6) return { state: 'closed', reason: 'weekend', localTime, nextOpen: null };
  const now = p.hour * 60 + p.minute;
  const first = e.sessions[0];
  const last = e.sessions[e.sessions.length - 1];
  if (now < minutes(first.open)) return { state: 'closed', reason: 'before_open', localTime, nextOpen: first.open };
  if (now >= minutes(last.close)) return { state: 'closed', reason: 'after_close', localTime, nextOpen: null };
  for (const s of e.sessions) {
    if (now >= minutes(s.open) && now < minutes(s.close)) return { state: 'open', reason: 'session', localTime, nextOpen: null };
  }
  const next = e.sessions.find((s) => minutes(s.open) > now)!;
  return { state: 'lunch', reason: 'lunch', localTime, nextOpen: next.open };
}

export interface ClockZone {
  label: string;
  time: string;
  zone: string;
}

export interface MarketClock {
  id: string;
  code: string;
  city: string;
  time: string;
  state: MarketState;
  stateText: string;
  title: string;
}

export interface WorldClock {
  local: ClockZone;
  utc: ClockZone;
  markets: MarketClock[];
}

function marketTitle(e: Exchange, s: MarketStatus): string {
  const what =
    s.reason === 'session'
      ? `open (${sessionText(e)})`
      : s.reason === 'lunch'
        ? `lunch break (reopens ${s.nextOpen} local)`
        : s.reason === 'weekend'
          ? 'closed for the weekend'
          : s.reason === 'before_open'
            ? `closed (opens ${s.nextOpen} local)`
            : `closed (${sessionText(e)})`;
  return `${e.city} (${e.code}) ${s.localTime}, ${what}. ${HOURS_NOTE}`;
}

/** Everything the header's clock shows at `date`; `localZone` is the browser's time zone. */
export function worldClock(date: Date, localZone: string): WorldClock {
  return {
    local: { label: 'Local', time: clockText(date, localZone), zone: localZone },
    utc: { label: 'UTC', time: clockText(date, 'UTC'), zone: 'UTC' },
    markets: EXCHANGES.map((e) => {
      const s = marketStatus(e, date);
      return {
        id: e.id,
        code: e.code,
        city: e.city,
        time: s.localTime,
        state: s.state,
        stateText: s.state,
        title: marketTitle(e, s),
      };
    }),
  };
}
