/**
 * What a floor holds, risks and hedges, as display values (GET /api/floors/{id}/risk). The server
 * writes the sentences; this turns its numbers into tiles and rows. Unknown is never shown as zero.
 */
import type { FloorRisk } from '../../../contract/types.ts';
import { formatEventTime, money, price, trend, type Trend } from './format.ts';
import type { TileView } from './page-views.ts';
import { ddText, pctPoints, shareText } from './pool-view.ts';

const DASH = '—';
type Position = FloorRisk['positions'][number];
type Limit = FloorRisk['limits'][number];

const STANCES: Record<FloorRisk['stance'], { label: string; tone: 'ok' | 'warn' | 'idle' }> = {
  flat: { label: 'No positions', tone: 'idle' },
  hedged: { label: 'Hedged', tone: 'ok' },
  partly_hedged: { label: 'Partly hedged', tone: 'warn' },
  unhedged: { label: 'Not hedged', tone: 'warn' },
  unknown: { label: 'Not known yet', tone: 'idle' },
};
export const stanceView = (s: FloorRisk['stance']) => STANCES[s];

const coin = (symbol: string) => symbol.replace(/USDT$/, '');
const plural = (n: number, noun: string) => `${n} ${noun}${n === 1 ? '' : 's'}`;
const wholePct = (v: number) => `${Math.round(v * 100)}%`;

/** A price with enough digits to tell a cheap coin's prices apart. */
function coinPrice(v: number | null): string {
  return v !== null && Math.abs(v) < 1 ? '$' + v.toPrecision(3) : price(v);
}

export function riskTiles(r: FloorRisk): TileView[] {
  const n = r.positions.length;
  const known = r.stance !== 'unknown';
  const estimate = 'estimate' as const;
  const [fall, rise] = [r.scenarios.find((s) => s.key === 'fall'), r.scenarios.find((s) => s.key === 'rise')];
  // The 10% move that hurts this floor: a fall, unless it is net short.
  const worst = rise && fall && rise.pnl < fall.pnl ? rise : fall;
  const nothing = known ? 'nothing is held' : 'positions not known yet';
  const drawdown = r.limits.find((l) => l.key === 'drawdown');
  return [
    {
      label: 'In the market', glossary: 'floor_in_market', kind: 'forward_paper', unit: 'USD',
      value: known ? money(r.in_market) : DASH,
      sub: !known ? nothing : n ? `${shareText(r.equity ? r.in_market / r.equity : 0)} of the floor, in ${plural(n, 'position')}` : 'no open positions',
      num: known ? r.in_market : null,
    },
    {
      label: worst?.key === 'rise' ? 'If every coin rises 10%' : 'If every coin falls 10%', glossary: 'floor_scenario',
      kind: estimate, unit: 'USD', value: worst ? money(worst.pnl, { signed: true }) : known ? '$0' : DASH,
      sub: worst ? `${pctPoints(worst.share * 100)} of the floor` : nothing, tone: trend(worst?.pnl ?? null, 0.5),
      num: worst ? worst.pnl : known ? 0 : null,
    },
    {
      label: 'Hedged', glossary: 'floor_hedged', kind: 'forward_paper', unit: 'fraction',
      value: r.hedged_share === null ? DASH : wholePct(r.hedged_share),
      sub: r.hedged_share !== null ? `of ${money(r.gross)} in positions` : known ? 'nothing to hedge' : nothing,
      num: r.hedged_share,
    },
    {
      label: 'Below its peak', glossary: 'current_drawdown', kind: 'forward_paper', unit: 'fraction',
      value: ddText(drawdown?.value), sub: drawdown ? `limit ${wholePct(drawdown.limit)}` : '', num: drawdown?.value ?? null,
    },
  ];
}

export function positionRow(p: Position) {
  return {
    name: `${p.side === 'long' ? 'Long' : 'Short'} ${coin(p.symbol)}`,
    side: p.side,
    market: p.market === 'spot' ? 'Coin' : 'Future',
    value: money(p.value),
    share: shareText(p.share),
    hedged: p.hedged ? 'Yes' : 'No',
    strategy: p.strategy_name,
    // The traders' own BTC short belongs to no strategy, so there is no page to open.
    href: p.strategy_id ? `/strategies/${encodeURIComponent(p.strategy_id)}` : null,
    traders: plural(p.traders, 'trader'),
    opened: formatEventTime(p.entry_time),
    entry: coinPrice(p.entry_price),
    mark: coinPrice(p.mark_price),
  };
}

/** Both sides of each coin, when any coin is held on both sides; otherwise the positions say it all. */
export function coinRows(r: FloorRisk) {
  if (!r.coins.some((c) => c.long > 0 && c.short > 0)) return [];
  return r.coins.map((c) => ({ coin: coin(c.symbol), long: money(c.long), short: money(c.short), left: money(Math.abs(c.net)) }));
}

export function scenarioRows(r: FloorRisk): { label: string; value: string; tone: Trend }[] {
  return r.scenarios.map((s) => ({ label: s.label, value: money(s.pnl, { signed: true }), tone: trend(s.pnl, 0.5) }));
}

export function limitText(l: Limit): string {
  return l.key === 'drawdown' ? `${ddText(l.value)} of the ${wholePct(l.limit)} limit` : `${l.value.toFixed(2)}× of the ${l.limit}× limit`;
}

/** When the positions are from: each strategy's last live decision, or the last daily close. */
export function asOfText(r: Pick<FloorRisk, 'as_of' | 'decided_at'>): string {
  if (r.decided_at) return `Paper positions after each strategy's last decision, the latest at ${formatEventTime(r.decided_at)} UTC`;
  return r.as_of ? `Paper positions at the close of ${r.as_of}` : '';
}
