import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { FloorRisk } from '../../contract/types.ts';
import { coinRows, limitText, positionRow, riskTiles, scenarioRows, stanceView } from '../src/services/floor-risk-view.ts';
import { floorRiskPart } from '../src/services/page-context.ts';

const long: FloorRisk['positions'][number] = {
  strategy_id: 'breakout-r2', strategy_name: 'breakout · r2', traders: 4, symbol: 'SOLUSDT', market: 'perp', side: 'long',
  value: 3450.4, share: 0.345, entry_time: '2026-12-18T04:00:00Z', entry_price: 57.5, mark_price: 58.0912, hedged: false,
};
const risk = (over: Partial<FloorRisk> = {}): FloorRisk => ({
  as_of: '2026-12-21', summary: 'Plain words.', stance: 'unhedged', equity: 10000, in_market: 4000, waiting: 5000, cash: 1000,
  unknown: 0, gross: 3450.4, net: 3450.4, leverage: 0.34, hedged_share: 0, positions: [long],
  coins: [{ symbol: 'SOLUSDT', long: 3450.4, short: 0, net: 3450.4, hedged: 0, offset: 0 }],
  scenarios: [
    { key: 'fall', label: 'Every coin falls 10%', pnl: -345.04, share: -0.0345 },
    { key: 'rise', label: 'Every coin rises 10%', pnl: 345.04, share: 0.0345 },
  ],
  hedging: 'This floor does not hedge.', remaining: [], controls: ['A rule.'],
  limits: [
    { key: 'drawdown', label: "Fall from the floor's peak", value: 0.0013, limit: 0.1, enforced: false },
    { key: 'leverage', label: 'Positions against capital', value: 0.34, limit: 3, enforced: false },
  ],
  ...over,
});
const flat = risk({ stance: 'flat', in_market: 0, gross: 0, net: 0, hedged_share: null, positions: [], coins: [], scenarios: [] });
const tiles = (r: FloorRisk) => Object.fromEntries(riskTiles(r).map((t) => [t.label, `${t.value} | ${t.sub}`]));

describe('riskTiles', () => {
  test('money in the market, the cost of a fall, the hedge and the drawdown limit', () => {
    assert.deepStrictEqual(tiles(risk()), {
      'In the market': '$4,000 | 40.0% of the floor, in 1 position',
      'If every coin falls 10%': '−$345 | −3.45% of the floor',
      'Hedged': '0% | of $3,450 in positions',
      'Below its peak': '0.13% | limit 10%',
    });
  });

  test('a net short is judged on a rise, the move that hurts it', () => {
    const r = risk({ net: -3450.4, scenarios: [
      { key: 'fall', label: '', pnl: 345.04, share: 0.0345 }, { key: 'rise', label: '', pnl: -345.04, share: -0.0345 }] });
    assert.strictEqual(tiles(r)['If every coin rises 10%'], '−$345 | −3.45% of the floor');
  });

  test('a flat floor risks nothing, and an unknown one is not called flat', () => {
    assert.strictEqual(tiles(flat)['In the market'], '$0 | no open positions');
    assert.strictEqual(tiles(flat)['If every coin falls 10%'], '$0 | nothing is held');
    assert.strictEqual(tiles(flat)['Hedged'], '— | nothing to hedge');
    const u = tiles(risk({ ...flat, stance: 'unknown', unknown: 900 }));
    assert.strictEqual(u['In the market'], '— | positions not known yet');
    assert.strictEqual(u['If every coin falls 10%'], '— | positions not known yet');
  });
});

describe('rows', () => {
  test('a position reads as a sentence would say it', () => {
    assert.deepStrictEqual(positionRow(long), {
      name: 'Long SOL', side: 'long', market: 'Future', value: '$3,450', share: '34.5%', hedged: 'No',
      strategy: 'breakout · r2', href: '/strategies/breakout-r2', traders: '4 traders', opened: 'Dec 18 04:00',
      entry: '$57.50', mark: '$58.09',
    });
    const spot = positionRow({ ...long, market: 'spot', side: 'short', hedged: true, traders: 1, entry_price: null, mark_price: 0.0512 });
    assert.deepStrictEqual([spot.name, spot.market, spot.hedged, spot.traders, spot.entry, spot.mark],
      ['Short SOL', 'Coin', 'Yes', '1 trader', '—', '$0.0512']);
  });

  test('the coin table appears only when a coin is held on both sides', () => {
    assert.deepStrictEqual(coinRows(risk()), []);
    const both = { symbol: 'BTCUSDT', long: 2000, short: 1500, net: 500, hedged: 1500, offset: 0 };
    assert.deepStrictEqual(coinRows(risk({ coins: [both] })), [{ coin: 'BTC', long: '$2,000', short: '$1,500', left: '$500' }]);
  });

  test('scenarios and limits', () => {
    assert.deepStrictEqual(scenarioRows(risk())[0], { label: 'Every coin falls 10%', value: '−$345', tone: 'down' });
    assert.deepStrictEqual(risk().limits.map(limitText), ['0.13% of the 10% limit', '0.34× of the 3× limit']);
  });

  test('stance badges', () => {
    assert.deepStrictEqual((['flat', 'hedged', 'partly_hedged', 'unhedged', 'unknown'] as const).map((s) => stanceView(s).label),
      ['No positions', 'Hedged', 'Partly hedged', 'Not hedged', 'Not known yet']);
  });
});

test('the assistant reads the same tiles and words', () => {
  const p = floorRiskPart(risk());
  assert.deepStrictEqual(p.numbers!.map((n) => n.value_text), ['$4,000', '−$345', '0%', '0.13%']);
  assert.ok(p.notes!.includes('Plain words.'));
  assert.ok(p.notes!.includes('This floor does not hedge.'));
});
