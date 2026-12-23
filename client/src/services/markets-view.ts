/**
 * The market panels (`/ws/markets`): which rows each one shows and what they say. Display only. DOM-free; the
 * component is market-panel, used in the CEO page's margins, on /markets and in its own window.
 */
import type { MarketsMessage, Mover } from '../../../contract/types.ts';
import { pct, trend, type Trend } from './format.ts';
import { tickPrice } from './ticker.ts';

export type PanelId = 'pulse' | 'gainers' | 'losers' | 'sectors' | 'regions' | 'funds';

export interface PanelInfo {
  id: PanelId;
  title: string;
  /** What it measures, in a sentence. */
  about: string;
  /** Choices of market, first one the default. */
  scopes: { id: string; label: string }[];
}

const MARKETS = [
  { id: 'all', label: 'All' },
  { id: 'stocks', label: 'Shares' },
  { id: 'crypto', label: 'Crypto' },
];

export const PANELS: PanelInfo[] = [
  { id: 'pulse', title: 'Market pulse', about: 'How many shares and coins are rising over 24 hours, and the usual gauges.', scopes: [] },
  { id: 'gainers', title: 'Top gainers', about: 'The largest rises over 24 hours among traded shares, funds and coins. Geared funds are left out.', scopes: MARKETS },
  { id: 'losers', title: 'Top losers', about: 'The largest falls over 24 hours among traded shares, funds and coins. Geared funds are left out.', scopes: MARKETS },
  { id: 'sectors', title: 'Sectors', about: 'Share sectors are the plain average of the shares priced here. Crypto sectors are the change in market value.', scopes: MARKETS.slice(1) },
  { id: 'regions', title: 'Regions', about: 'Each region is read from one fund that tracks its shares.', scopes: [] },
  { id: 'funds', title: 'Blue chips and ETFs', about: 'Our fund beside index funds, sector funds and large companies. The last column is 30 days against the S&P 500 fund.', scopes: [] },
];

export const PRICED_BY =
  'Shares and funds are priced by tokens that follow them and trade around the clock, so they can differ a little from the exchange.';

export const panelInfo = (id: string): PanelInfo | undefined => PANELS.find((p) => p.id === id);

export interface Cell {
  text: string;
  tone: Trend;
}

export interface PanelRow {
  key: string;
  label: string;
  detail: string;
  /** The price, where the row is one thing with a price. */
  price: string | null;
  /** Streamed now; false for a polled price; null where that does not apply. */
  live: boolean | null;
  group: string | null;
  cells: Cell[];
}

export interface PanelView {
  columns: string[];
  /** The glossary entry that defines each column. */
  definitions: string[];
  rows: PanelRow[];
  /** Shown when there are no rows. */
  empty: string;
}

const DEFINITIONS: Record<string, string> = { '24 h': 'market_24h', Day: 'market_24h', '30 days': 'market_30d', 'vs S&P': 'vs_sp500' };
const DEAD = 0.00005;
const change = (v: number | null): Cell => ({ text: pct(v), tone: trend(v, DEAD) });
const points = (v: number | null): Cell => ({ text: v === null ? '—' : pct(v).replace('%', ' pp'), tone: trend(v, DEAD) });

function moverRow(m: Mover): PanelRow {
  const where = m.kind === 'crypto' ? 'Crypto' : m.kind === 'etf' ? 'Fund' : (m.sector ?? 'Share');
  return { key: `${m.kind}:${m.symbol}`, label: m.symbol, detail: `${m.name} · ${where}`, price: tickPrice(m.price), live: m.live, group: null, cells: [change(m.change_24h)] };
}

/** `limit`: the rows a short panel shows. */
export function panelView(id: PanelId, m: MarketsMessage, scope: string | null, limit = Infinity): PanelView {
  const scopes = panelInfo(id)!.scopes;
  const chosen = scopes.find((s) => s.id === scope)?.id ?? scopes[0]?.id;
  const view = (columns: string[], rows: PanelRow[]): PanelView => ({
    columns,
    definitions: columns.map((c) => DEFINITIONS[c]),
    rows: rows.slice(0, limit),
    empty: m.enabled ? 'No prices yet. The lists fill within a few minutes of starting.' : 'The market panels are off on this server.',
  });
  switch (id) {
    case 'gainers':
    case 'losers': {
      const sign = id === 'gainers' ? -1 : 1;
      const markets = chosen === 'stocks' ? [m.movers.stocks] : chosen === 'crypto' ? [m.movers.crypto] : [m.movers.stocks, m.movers.crypto];
      const rows = markets.flatMap((x) => x[id]).sort((a, b) => sign * (a.change_24h - b.change_24h));
      return view(['24 h'], rows.slice(0, 10).map(moverRow));
    }
    case 'sectors':
      return view(
        ['24 h', '30 days'],
        (chosen === 'crypto' ? m.sectors.crypto : m.sectors.stocks).map((s) => ({
          key: s.name, label: s.name, price: null, live: null, group: null,
          detail: s.count === null ? '' : `${s.up} of ${s.count} rising${s.best ? ` · best ${s.best}` : ''}`,
          cells: [change(s.change_24h), change(s.change_30d)],
        }))
      );
    case 'regions':
      return view(['24 h', '30 days'], m.regions.map((r) => ({
        key: r.name, label: r.name, detail: r.fund, price: null, live: null, group: null, cells: [change(r.change_24h), change(r.change_30d)],
      })));
    case 'funds': {
      const short = limit !== Infinity;
      const rows = m.funds.filter((f) => !short || f.group === 'Our fund' || f.group === 'Index funds');
      return view(['Day', '30 days', 'vs S&P'], rows.map((f) => ({
        key: f.symbol, label: f.paper ? f.name : f.symbol, price: null, live: f.paper ? null : f.live, group: f.group,
        detail: f.paper ? `paper, to ${f.as_of ?? 'an unknown day'}` : f.name,
        cells: [change(f.change_24h), change(f.change_30d), points(f.vs_sp500_30d)],
      })));
    }
    case 'pulse':
      return view(['24 h'], m.pulse.map((p) => ({
        key: p.key, label: p.name, price: null, live: null, group: null,
        detail: p.count === null ? '' : `average ${pct(p.change_24h)}`,
        cells: [p.count === null ? change(p.change_24h) : { text: `${p.up} of ${p.count}`, tone: trend((p.up ?? 0) / p.count - 0.5, DEAD) }],
      })));
  }
}

export interface Freshness {
  text: string;
  state: 'live' | 'delayed' | 'down';
}

/** How current the panels are. `connected`: the socket to our server is up. */
export function freshness(m: MarketsMessage | null, connected: boolean): Freshness {
  if (!connected) return m ? { text: 'Reconnecting, prices not live', state: 'down' } : { text: 'Connecting', state: 'delayed' };
  const state = (name: string) => m?.sources.find((s) => s.name === name)?.state;
  if (state('Binance') === 'ok') return { text: 'Live', state: 'live' };
  if (state('CoinGecko') === 'ok') return { text: 'A minute or two behind', state: 'delayed' };
  if (state('CoinGecko') === 'down' || state('Binance') === 'down') return { text: 'Prices not arriving', state: 'down' };
  return { text: 'Waiting for prices', state: 'delayed' };
}
