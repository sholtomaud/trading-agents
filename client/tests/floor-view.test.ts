import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { FloorSnapshot, PriceData } from '../../contract/types.ts';
import {
  ageText,
  countdown,
  floorView,
  gauge,
  latestPrices,
  liveFloor,
  nextDecision,
} from '../src/services/floor-view.ts';
import { goldenFloor } from './fixtures/floor-golden.ts';

const NOW = Date.parse('2026-12-16T09:30:00Z');
const at = '2026-12-16T09:30:00Z';
const BTC_ENTRY = 46428.74;
const ETH_ENTRY = 1431.96;
const close = (a: number, b: number, eps = 1e-6) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);
const price = (symbol: string, c: number): PriceData => ({ symbol, t: '2026-12-16T09:29:00Z', close: c });
const both = { BTCUSDT: { close: 50000, at }, ETHUSDT: { close: 1500, at } };
const agent = (f: ReturnType<typeof liveFloor>, id: string) => f.agents.find((a) => a.trial_id === id)!;

describe('floor view: prices', () => {
  test('latestPrices takes the newest of the floor snapshot and the stream', () => {
    const floor: FloorSnapshot = {
      ...goldenFloor,
      prices: [
        { symbol: 'BTCUSDT', close: 1, t: at, received_at: '2026-12-16T09:29:00Z' },
        { symbol: 'ETHUSDT', close: 2, t: at, received_at: '2026-12-16T09:29:30Z' },
      ],
    };
    const got = latestPrices(floor, { BTCUSDT: price('BTCUSDT', 3), ETHUSDT: price('ETHUSDT', 4) }, {
      BTCUSDT: '2026-12-16T09:29:10Z',
      ETHUSDT: '2026-12-16T09:29:20Z',
    });
    assert.deepStrictEqual(got, {
      BTCUSDT: { close: 3, at: '2026-12-16T09:29:10Z' },
      ETHUSDT: { close: 2, at: '2026-12-16T09:29:30Z' },
    });
    assert.deepStrictEqual(latestPrices(null, {}, {}), {});
  });
});

describe('floor view: intraday estimate', () => {
  test('without a price nothing intraday is shown', () => {
    const f = liveFloor(goldenFloor, {}, NOW, 'ok');
    assert.strictEqual(f.live, false);
    assert.strictEqual(f.ageSeconds, null);
    const carry = agent(f, 'carry_btc_eth');
    assert.strictEqual(carry.gross_exposure, null);
    assert.strictEqual(carry.unrealised_pnl, null);
    assert.strictEqual(f.totals.equity, null);
    close(f.totals.drawdown, goldenFloor.totals.drawdown);
  });

  test('a live price marks the carry legs: hedged, so they net to zero', () => {
    const f = liveFloor(goldenFloor, both, NOW, 'ok');
    assert.strictEqual(f.live, true);
    assert.strictEqual(f.ageSeconds, 0);
    const carry = agent(f, 'carry_btc_eth');
    const units = 5000 / BTC_ENTRY;
    close(carry.positions[0].unrealised_pnl!, units * (50000 - BTC_ENTRY));
    close(carry.positions[1].unrealised_pnl!, -units * (50000 - BTC_ENTRY));
    const gross = 2 * units * 50000 + 2 * (5000 / ETH_ENTRY) * 1500;
    close(carry.gross_exposure!, gross);
    close(carry.net_exposure!, 0);
    close(carry.unrealised_pnl!, 0);
    close(carry.intraday_equity!, 9975.23);
    close(carry.leverage!, gross / 9975.23);
    close(f.totals.equity!, 8957.68 + 10000 + 9975.23);
    close(f.totals.gross!, gross);
    close(f.totals.leverage!, gross / (8957.68 + 10000 + 9975.23));
    assert.strictEqual(agent(f, 'hourly_5x').gross_exposure, 0);
  });

  test('a stale price or a feed that is down is not live', () => {
    const old = '2026-12-16T09:27:59Z';
    const stale = liveFloor(goldenFloor, { BTCUSDT: { close: 1, at: old }, ETHUSDT: { close: 1, at: old } }, NOW, 'ok');
    assert.strictEqual(stale.live, false);
    assert.strictEqual(stale.ageSeconds, 121);
    assert.strictEqual(agent(stale, 'carry_btc_eth').gross_exposure, null);
    assert.strictEqual(liveFloor(goldenFloor, both, NOW, 'down').live, false);
  });

  test('a short velez position gains when the price falls', () => {
    const floor: FloorSnapshot = structuredClone(goldenFloor);
    const hourly = floor.agents.find((a) => a.trial_id === 'hourly_5x')!;
    hourly.state = 'in_position';
    hourly.base_equity = 10000;
    hourly.positions = [
      {
        ...goldenFloor.agents[0].positions[0],
        trial_id: 'hourly_5x',
        leg: 'short',
        side: 'short',
        units: 0.1,
        entry_price: 50000,
        ref_price: 50000,
        entry_notional: 5000,
        pnl_since: 'entry',
      },
    ];
    const f = liveFloor(floor, { ...both, BTCUSDT: { close: 49000, at } }, NOW, 'ok');
    const a = agent(f, 'hourly_5x');
    close(a.unrealised_pnl!, 100);
    close(a.intraday_equity!, 10100);
    close(a.net_exposure!, -4900);
    close(a.drawdown!, 1 - 10100 / 10245.72);
  });
});

describe('floor view: clocks and gauges', () => {
  test('the next decision is the next close of the engine bar', () => {
    assert.deepStrictEqual(nextDecision(NOW, 3600), { at: Date.parse('2026-12-16T10:00:00Z'), inMs: 30 * 60_000 });
    assert.strictEqual(nextDecision(NOW, 86400).at, Date.parse('2026-12-17T00:00:00Z'));
    assert.strictEqual(countdown(30 * 60_000), '30m 00s');
    assert.strictEqual(countdown(14.5 * 3600_000), '14h 30m');
    assert.strictEqual(countdown(5_000), '0m 05s');
  });

  test('price age reads in seconds, then minutes', () => {
    assert.strictEqual(ageText(null), 'no price yet');
    assert.strictEqual(ageText(4), '4 s ago');
    assert.strictEqual(ageText(125), '2 min ago');
    assert.strictEqual(ageText(7300), '2 h ago');
  });

  test('a gauge places the value and the limit on one scale', () => {
    assert.deepStrictEqual(gauge(1.5, 3), { fraction: 0.375, limitAt: 0.75, over: false });
    assert.deepStrictEqual(gauge(5, 3), { fraction: 1, limitAt: 0.6, over: true });
    assert.deepStrictEqual(gauge(null, 3), { fraction: 0, limitAt: 0.75, over: false });
  });
});

describe('floor view: page model', () => {
  test('agent rows, ledger and banner without live prices', () => {
    const v = floorView(goldenFloor, {}, NOW, 'ok');
    assert.strictEqual(v.banner.live, false);
    assert.match(v.banner.text, /No live prices/);
    assert.match(v.advisory, /never trades/);
    const carry = v.agents.find((a) => a.id === 'carry_btc_eth')!;
    assert.strictEqual(carry.stateLabel, 'In position');
    assert.strictEqual(carry.position, 'Long spot / short perp BTC, ETH · $10,000 each side at entry');
    assert.strictEqual(carry.exposure, '—');
    assert.strictEqual(carry.next, 'in 14h 30m');
    const hourly = v.agents.find((a) => a.id === 'hourly_5x')!;
    assert.strictEqual(hourly.stateLabel, 'Flat');
    assert.strictEqual(hourly.position, 'No open position');
    assert.strictEqual(hourly.next, 'in 30m 00s');
    const total = v.ledger.at(-1)!;
    assert.deepStrictEqual(
      [total.name, total.cashIn, total.fees, total.realised],
      ['Floor', '$30,000.00', '$164.74', '−$1,042.31']
    );
    const carryRow = v.ledger.find((r) => r.name === 'funding carry BTC+ETH')!;
    assert.strictEqual(carryRow.funding, 'n/a');
    assert.strictEqual(v.breaches.length, 0);
    assert.strictEqual(v.risk.find((g) => g.label === 'Floor gross leverage')!.value, '0.69×');
    assert.match(v.risk.find((g) => g.label === 'Floor gross leverage')!.sub, /at entry prices/);
  });

  test('with live prices the numbers are labelled as an intraday estimate', () => {
    const v = floorView(goldenFloor, both, NOW, 'ok');
    assert.strictEqual(v.banner.live, true);
    assert.match(v.banner.text, /Intraday estimate from live prices/);
    const carry = v.agents.find((a) => a.id === 'carry_btc_eth')!;
    assert.strictEqual(carry.exposure, '$21,244');
    assert.strictEqual(carry.unrealised, '$0.00');
    assert.strictEqual(carry.priceAge, '0 s ago');
  });

  test('simulated prices from the fake feed say so', () => {
    const v = floorView({ ...goldenFloor, feed_kind: 'fake', simulated_prices: true }, both, NOW, 'ok');
    assert.match(v.banner.text, /simulated/i);
  });

  test('breaches are listed with their message', () => {
    const floor: FloorSnapshot = {
      ...goldenFloor,
      breaches: [
        {
          key: 'hourly_5x:drawdown',
          scope: 'trial',
          trial_id: 'hourly_5x',
          metric: 'drawdown',
          value: 0.1257,
          limit: 0.1,
          since: at,
          message: 'Advisory: velez-agent hourly 5x drawdown 12.57% is over the 10.00% limit (from the daily marks). Paper only; nothing was halted.',
        },
      ],
    };
    const v = floorView(floor, {}, NOW, 'ok');
    assert.deepStrictEqual(v.breaches, [
      { title: 'velez-agent hourly 5x · drawdown', value: '12.57% over 10.00%', since: 'Dec 16 09:30', message: floor.breaches[0].message },
    ]);
  });
});
