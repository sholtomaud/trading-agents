/**
 * The live desk's view of one strategy (GET /api/desk/strategies/{id}): how often it decides, what it
 * holds and its latest paper trades. Official marks and ranks stay with the daily replay.
 */
import type { DeskDetail } from '../../../contract/types.ts';
import { formatEventTime, money, sentence, trend, type Trend } from './format.ts';

const TRADES_SHOWN = 10;

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const at = (ts: string | null) => (ts ? `${formatEventTime(ts)} UTC` : '—');
const figure = (v: number) => money(v, { decimals: 2 }).slice(1);

/** One sentence on what the desk is doing with it. */
export function deskLine(d: DeskDetail): string {
  if (d.status === 'waiting') return `Waiting: ${d.reason ?? 'no decision yet'}.`;
  const how = `It decides ${d.cadence} on closed bars and trades on paper at that close, after full costs.`;
  if (!d.live) return `Recorded data, not live. ${how}`;
  if (d.late) return `${how} The latest prices are late, so it has not made its next decision.`;
  return how;
}

export interface DeskFact {
  label: string;
  value: string;
}

export function deskFacts(d: DeskDetail): DeskFact[] {
  const held = d.legs.map(
    (l) => `${capital(l.side)} ${money(l.notional)} of ${l.symbol}${l.market === 'perp' ? ' perp' : ''} (${(l.share * 100).toFixed(1)}% of its equity)`
  );
  return [
    { label: 'Decides', value: d.cadence ? capital(d.cadence) : '—' },
    { label: 'Last decision', value: at(d.last_decision_at) },
    { label: 'Next decision', value: d.live ? at(d.next_decision_at) : '—' },
    { label: 'Paper book now', value: money(d.equity, { decimals: 2 }) },
    { label: 'Position', value: d.status === 'waiting' ? '—' : held.join(' · ') || `None: it is in cash${d.waiting_for ? `. ${sentence(d.waiting_for)}` : ''}` },
  ];
}

export interface DeskTradeRow {
  side: string;
  symbol: string;
  entry: string;
  exit: string;
  pnl: string;
  tone: Trend;
}

export function deskTrades(d: DeskDetail): DeskTradeRow[] {
  return d.trades.slice(0, TRADES_SHOWN).map((t) => ({
    side: capital(t.side),
    symbol: t.symbol,
    entry: `${formatEventTime(t.entry_at)} at ${figure(t.entry_price)}`,
    exit:
      t.exposure_after !== null
        ? `To ${(t.exposure_after * 100).toFixed(0)}% invested`
        : t.exit_at && t.exit_price !== null
          ? `${formatEventTime(t.exit_at)} at ${figure(t.exit_price)}`
          : 'Open',
    pnl: money(t.pnl, { signed: true, decimals: 2 }),
    tone: trend(t.pnl),
  }));
}
