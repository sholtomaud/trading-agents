/** The traders' risk decisions as display rows (GET /api/floors/{id}/risk-calls). The server writes the reasons. */
import type { FloorRiskCalls } from '../../../contract/types.ts';
import { money } from './format.ts';

type Call = FloorRiskCalls['traders'][number];

function decision(c: Call): string {
  if (c.invested <= 0) return 'In cash';
  if (c.action === 'hedge') return `Hedged ${money(c.hedge_usd)}`;
  if (c.action === 'cut') return c.kept > 0 ? `Cut to ${Math.round(c.kept * 100)}%` : 'Cut to cash';
  return 'Kept';
}

export function callRows(calls: Call[]) {
  return calls.map((c) => ({
    date: c.date,
    trader: c.trader_name,
    href: `/traders/${encodeURIComponent(c.trader_id)}`,
    decision: decision(c),
    tone: c.action === 'hold' ? '' : 'warn',
    below: `${(c.fall * 100).toFixed(1)}% of ${Number((c.drawdown_limit * 100).toFixed(1))}%`,
    reason: c.reason,
  }));
}
