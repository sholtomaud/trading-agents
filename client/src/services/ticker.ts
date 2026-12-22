/**
 * The header's price ticker: rows from /ws/live (GET /api/ticker until it answers), overridden by newer `price` messages from
 * the stream, and whether the prices are fresh. Prices are display only: nothing here feeds P&L.
 */
import type { LiveMessage, PriceData, TickerItem } from '../../../contract/types.ts';
import { pct, price, trend, type Trend } from './format.ts';
import type { Connection } from './stream-client.ts';

export type Feed = 'ok' | 'lagging' | 'down';

export interface TickerRow {
  symbol: string;
  label: string;
  value: number | null;
  price: string;
  /** Change over 24 hours, where the feed gives the open; else null. */
  change: string | null;
  tone: Trend;
}

/** `BTCUSDT` → `BTC`. */
export function symbolLabel(symbol: string): string {
  return symbol.length > 4 && symbol.endsWith('USDT') ? symbol.slice(0, -4) : symbol;
}

/** A price with cents, or five significant digits (down to 8 decimals) under $1, so a cheap coin is seen to move. */
export function tickPrice(v: number | null): string {
  if (v === null || v >= 1 || v <= 0) return price(v);
  const decimals = Math.min(8, 4 - Math.floor(Math.log10(v)));
  return '$' + v.toFixed(decimals);
}

/** The tape's items: the live socket's once it has prices, else the polled ones. */
export function tickerPrices(polled: TickerItem[], live: LiveMessage | null): TickerItem[] {
  return live?.prices.some((p) => p.price !== null) ? live.prices : polled;
}

function row(symbol: string, value: number | null, open: number | null): TickerRow {
  const ch = value !== null && open ? value / open - 1 : null;
  return {
    symbol,
    label: symbolLabel(symbol),
    value,
    price: tickPrice(value),
    change: ch === null ? null : pct(ch),
    tone: ch === null ? 'flat' : trend(ch, 0.00005),
  };
}

const newer = (a: string | null, b: string) => a === null || Date.parse(b) >= Date.parse(a);

/** The polled items in their order, then symbols only the stream has (alphabetical). */
export function tickerRows(items: TickerItem[], prices: Record<string, PriceData>): TickerRow[] {
  const rows = items.map((i) => {
    const p = prices[i.symbol];
    const value = p && newer(i.t, p.t) ? p.close : i.price;
    return row(i.symbol, value, i.open_24h);
  });
  const known = new Set(items.map((i) => i.symbol));
  const extra = Object.keys(prices)
    .filter((s) => !known.has(s))
    .sort()
    .map((s) => row(s, prices[s].close, null));
  return rows.concat(extra);
}

export interface TickerHealthInput {
  connection: Connection;
  /** `status.feed` from the stream; null before the snapshot. */
  streamFeed: Feed | null;
  /** `feed` from the last GET /api/ticker; null before it answered. */
  tickerFeed: Feed | null;
  /** The server replays recorded closes (the fake feed). */
  simulated: boolean;
  rows: number;
}

export interface TickerHealth {
  stale: boolean;
  /** The marker shown beside the prices, or null for none. */
  text: string | null;
  simulated: boolean;
}

export function tickerHealth(h: TickerHealthInput): TickerHealth {
  if (h.connection === 'offline') return { stale: true, text: 'Prices stale · server offline', simulated: h.simulated };
  const feed = h.connection === 'live' && h.streamFeed ? h.streamFeed : (h.tickerFeed ?? h.streamFeed);
  if (feed === 'lagging' || feed === 'down') return { stale: true, text: `Prices stale · feed ${feed}`, simulated: h.simulated };
  if (h.rows === 0) return { stale: false, text: 'No prices from the feed yet', simulated: h.simulated };
  if (h.simulated) return { stale: false, text: 'Simulated prices (fake feed)', simulated: true };
  return { stale: false, text: null, simulated: false };
}

/** Which way a price moved, for a brief flash; null when it did not or either is unknown. */
export function flashDirection(prev: number | null | undefined, next: number | null): 'up' | 'down' | null {
  if (prev === null || prev === undefined || next === null || prev === next) return null;
  return next > prev ? 'up' : 'down';
}
