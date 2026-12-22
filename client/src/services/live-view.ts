/** The fund at live prices (`/ws/live`) as display values. Every number is an estimate; official marks stay daily. */
import type { LiveMessage, LivePosition, LiveStrategy } from '../../../contract/types.ts';
import { money, trend, type Trend } from './format.ts';
import { symbolLabel, tickPrice } from './ticker.ts';

export interface LiveTile {
  label: string;
  value: string;
  sub: string;
  tone: Trend;
  glossary?: string;
}

export interface LiveRow {
  id: string;
  name: string;
  href: string;
  position: string;
  price: string;
  exposure: string;
  pnl: string;
  tone: Trend;
  /** The fund's dollars in the strategy, or `none`. */
  held: string;
}

export interface LiveView {
  live: boolean;
  status: string;
  tiles: LiveTile[];
  rows: LiveRow[];
  summary: string;
  /** Why the fund's number stands still, when prices move and it does not. */
  note: string | null;
}

const cents = (v: number | null) => money(v, { signed: true, decimals: 2 });

function sum(positions: LivePosition[]): number | null {
  return positions.some((p) => p.exposure === null) ? null : positions.reduce((s, p) => s + p.exposure!, 0);
}

function row(s: LiveStrategy): LiveRow {
  const bySymbol = [...new Map(s.positions.map((p) => [p.symbol, p])).values()];
  const names = bySymbol.map((p) => symbolLabel(p.symbol)).join(', ');
  const side = s.hedged ? 'Hedged' : s.positions[0].side === 'short' ? 'Short' : 'Long';
  return {
    id: s.id,
    name: s.name,
    href: `/strategies/${encodeURIComponent(s.id)}`,
    position: `${side} ${names}`,
    price: bySymbol.map((p) => tickPrice(p.price)).join(', '),
    exposure: money(sum(s.positions)),
    pnl: cents(s.pnl),
    tone: trend(s.pnl),
    held: s.fund_dollars > 0 ? money(s.fund_dollars) : 'none',
  };
}

const count = (n: number) => `${n} ${n === 1 ? 'strategy holds' : 'strategies hold'} a position`;

export function liveView(m: LiveMessage | null): LiveView | null {
  if (!m || m.feed_kind === 'none' || !m.fund) return null;
  const f = m.fund;
  const status = m.feed === 'down' ? 'Feed down, reconnecting' : !m.live ? 'Waiting for prices' : m.simulated ? 'Simulated prices' : 'Live';
  const day = f.mark_date ? `the close of ${f.mark_date}` : 'the start';
  const idle = m.live && f.pnl !== null && f.strategies.every((s) => s.fund_dollars === 0 || s.hedged);
  return {
    live: m.live,
    status,
    tiles: [
      { label: 'Fund now', value: money(f.equity, { decimals: 2 }), sub: `${money(f.mark_equity)} at ${day}`, tone: 'flat' },
      { label: 'Since the last daily mark', value: cents(f.pnl), sub: `estimate since ${day}`, tone: trend(f.pnl), glossary: 'live_pnl' },
      ...f.floors.map((fl) => ({
        label: fl.name,
        value: cents(fl.pnl),
        sub: `${money(fl.equity ?? fl.mark_equity)} ${fl.equity === null ? 'at the mark' : 'now'}`,
        tone: trend(fl.pnl),
        glossary: 'live_pnl',
      })),
    ],
    rows: f.strategies.map(row),
    summary: `${count(f.open)}, ${f.flat} hold nothing${f.unknown ? `, ${f.unknown} not known` : ''}.`,
    note: idle
      ? 'The fund stands still because no fund money is in an open position that can move: its traders hold cash or fully hedged pairs.'
      : null,
  };
}
