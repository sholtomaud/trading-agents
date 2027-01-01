import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { FloorDetail, Fund, LiveMessage, Overnight, Owner, Treasury } from '../../contract/types.ts';
import { fundPageView, type FundPageData } from '../src/services/fund-page-view.ts';

// Made-up amounts: they check the sums and the words, and stand for no result.

const forward = (days: number, ret: number | null) =>
  ({ days, return_pct: ret, sharpe: null, max_drawdown: null, vs_benchmark_pct: null, trades: 0 });

const fund = (over: Partial<Fund> = {}) =>
  ({
    as_of: '2026-12-15', capital: 20000, equity_now: 20300, forward: forward(13, 1.5), judge_days: 90,
    floors: [
      { id: 'market_neutral', name: 'Market-neutral', capital: 10000, equity_now: 9900, forward: forward(9, -1), rank: 2, traders: 1 },
      { id: 'directional', name: 'Directional', capital: 10000, equity_now: 10400, forward: forward(13, 4), rank: 1, traders: 2 },
    ],
    curves: [{ floor: 'directional', name: 'Directional', equity: [['2026-12-02', 1], ['2026-12-15', 1.04]] }],
    top_strategies: [], tuning: [],
    lab: { enabled: true, agents: 60, searching: 50, evaluating: 0, graduated: 2, trials: 900, workers: 1, discovered_7d: 0 },
    ...over,
  }) as unknown as Fund;

const trader = (id: string, name: string, equity: number, pnl: number, holdings: unknown[] = []) =>
  ({ id, name, equity_now: equity, pnl, holdings, forward: forward(13, pnl / 50) });

const details = [
  { id: 'directional', traders_list: [
    trader('d1', 'Directional Top 1', 6000, 500, [{ strategy_id: 's', strategy_name: 'trend 1d', weight: 1 }]),
    trader('d2', 'Directional Momentum', 4400, -100)] },
  { id: 'market_neutral', traders_list: [trader('m1', 'Market-neutral Top 1', 9900, -100)] },
] as unknown as FloorDetail[];

const line = (kind: string, label: string, monthly: number, last_30d: number) => ({ kind, label, monthly, last_30d, source: 'config' });
const treasury = (over: Partial<Treasury> = {}) =>
  ({
    as_of: '2026-12-15', nav: 20150, costs_monthly: 330, costs_30d: 150,
    costs: [line('hosting', 'Hosting', 30, 13), line('salary', 'CEO salary', 300, 137), line('other', 'Other fixed costs', 0, 0),
      line('exchange_fees', 'Exchange fees (inside trading income, not added again)', 12, 12)],
    ...over,
  }) as unknown as Treasury;

const owner = (flows: { usd: number }[] = []) =>
  ({ as_of: '2026-12-15', answers: [{ key: 'trading', answer: 'Yes: 1 position open', why: 'why', status: 'ok' }], flows }) as unknown as Owner;
const overnight = {
  verdict: { status: 'warn', text: 'Check the price feed.' },
  value: [{ date: '2026-12-02', fund: 20000, btc: 20000 }, { date: '2026-12-15', fund: 20150, btc: 15000 }],
} as unknown as Overnight;

const data = (over: Partial<FundPageData> = {}): FundPageData => ({
  fund: fund(), details, treasury: treasury(), owner: owner(), overnight, live: null, ...over,
});

const live = (over = {}) =>
  ({
    live: true, feed: 'ok', feed_kind: 'binance', simulated: false,
    fund: { mark_date: '2026-12-15', mark_equity: 20300, pnl: 25, equity: 20325, strategies: [], idle: [],
      floors: [{ id: 'directional', pnl: 25 }, { id: 'market_neutral', pnl: 0 }] },
    ...over,
  }) as unknown as LiveMessage;

const sums = (v: ReturnType<typeof fundPageView>) => v.sums.map((s) => [s.label, s.value]);

describe('how the fund is going', () => {
  test('one worth, one result in words, and sums that add up to it', () => {
    const v = fundPageView(data());
    assert.strictEqual(v.worth, '$20,150');
    assert.strictEqual(v.worthAt, 'at the close of Dec 15, 2026');
    assert.strictEqual(v.result, 'Up $150 (+0.75%) since it started on Dec 2, 2026');
    assert.strictEqual(v.tone, 'up');
    assert.deepStrictEqual(sums(v), [
      ['Started with', '$20,000'],
      ['Made by trading', '+$300'],
      ['Spent', '−$150'],
      ['Worth now', '$20,150'],
    ]);
  });

  test('live prices move the worth, in a sum of their own', () => {
    const v = fundPageView(data({ live: live() }));
    assert.strictEqual(v.worth, '$20,175');
    assert.strictEqual(v.worthAt, 'at live prices');
    assert.deepStrictEqual(sums(v)[2], ['Since the last close', '+$25']);
    assert.strictEqual(v.hasLive, true);
    assert.strictEqual(v.floors[0].live, '+$25.00');
  });

  test('simulated prices say so', () => {
    assert.strictEqual(fundPageView(data({ live: live({ simulated: true }) })).worthAt, 'at simulated prices');
  });

  test('a dead feed, or one from another close, is not used', () => {
    for (const l of [live({ live: false }), live({ feed_kind: 'none' }), live({ fund: { mark_date: '2026-12-14', pnl: 9, floors: [] } })]) {
      const v = fundPageView(data({ live: l }));
      assert.strictEqual(v.worth, '$20,150');
      assert.strictEqual(v.hasLive, false);
    }
  });

  test('money the owner moved is not profit, and not spending', () => {
    const v = fundPageView(data({ treasury: treasury({ nav: 21150 }), owner: owner([{ usd: 1500 }, { usd: -500 }]) }));
    assert.strictEqual(v.result, 'Up $150 (+0.71%) since it started on Dec 2, 2026');
    assert.deepStrictEqual(sums(v).map((s) => s[0]), ['Started with', 'You added', 'Made by trading', 'Spent', 'Worth now']);
    assert.strictEqual(v.sums[3].value, '−$150');
  });

  test('a loss says down and lost', () => {
    const v = fundPageView(data({ fund: fund({ equity_now: 19900 }), treasury: treasury({ nav: 19750 }) }));
    assert.strictEqual(v.result, 'Down $250 (−1.25%) since it started on Dec 2, 2026');
    assert.deepStrictEqual(sums(v)[1], ['Lost by trading', '−$100']);
  });

  test('a fund with no closed day reads as new, not as missing', () => {
    const v = fundPageView(data({
      fund: fund({ as_of: null, equity_now: 20000, forward: forward(0, null) as Fund['forward'], curves: [] }),
      treasury: treasury({ as_of: null, nav: 20000, costs_30d: 0 }), overnight: null,
    }));
    assert.strictEqual(v.result, 'A new fund: its first day has not closed yet');
    assert.strictEqual(v.worth, '$20,000');
    assert.strictEqual(v.chart, null);
  });

  test('a fund restarted at its latest close is new too, and has a start date', () => {
    const v = fundPageView(data({ fund: fund({ equity_now: 20000, forward: forward(0, null) as Fund['forward'] }), treasury: treasury({ nav: 20000 }) }));
    assert.match(v.result, /^A new fund/);
  });

  test('without the treasury, spending is unknown rather than zero', () => {
    for (const t of [null, treasury({ as_of: '2026-12-14' })]) {
      const v = fundPageView(data({ treasury: t }));
      assert.strictEqual(v.worth, '$20,300');
      assert.deepStrictEqual(sums(v)[2], ['Spent', 'unknown']);
      assert.match(v.worthAt, /before spending/);
    }
  });

  test('too early to judge, until the judging days have passed', () => {
    assert.strictEqual(fundPageView(data()).early, 'Day 13. Trading results mean little before about day 90.');
    assert.strictEqual(fundPageView(data({ fund: fund({ forward: forward(90, 1) as Fund['forward'] }) })).early, null);
  });

  test('is it trading, and does anything need you', () => {
    const v = fundPageView(data());
    assert.deepStrictEqual(v.checks, [
      { label: 'Trading', text: 'Yes: 1 position open', status: 'ok' },
      { label: 'Needs you', text: 'Check the price feed.', status: 'warn' },
    ]);
    const safe = { ...overnight, verdict: { status: 'ok', text: 'Safe to sleep.' } } as Overnight;
    assert.deepStrictEqual(fundPageView(data({ overnight: safe })).checks[1], { label: 'Needs you', text: 'Nothing. Safe to sleep.', status: 'ok' });
  });
});

describe('spending', () => {
  test('only the costs there are, a month and over the last 30 days; trading fees are not added again', () => {
    const s = fundPageView(data()).spending!;
    assert.deepStrictEqual(s.lines.map((l) => [l.label, l.monthly, l.last30]), [['Hosting', '$30', '$13'], ['CEO salary', '$300', '$137']]);
    assert.deepStrictEqual([s.monthly, s.last30], ['$330', '$150']);
    assert.strictEqual(s.fees, 'Trading fees of $12 over the last 30 days are already inside each profit or loss.');
  });

  test('no costs entered', () => {
    const s = fundPageView(data({ treasury: treasury({ nav: 20300, costs_monthly: 0, costs_30d: 0, costs: [] }) })).spending!;
    assert.deepStrictEqual(s.lines, []);
    assert.strictEqual(s.fees, null);
  });

  test('no treasury, no spending', () => assert.strictEqual(fundPageView(data({ treasury: null })).spending, null));
});

describe('floors and their agents', () => {
  test('the best floor first, each with its profit or loss and its agents', () => {
    const [d, m] = fundPageView(data()).floors;
    assert.deepStrictEqual([d.name, d.worth, d.pnl, d.pct, d.tone, d.href], ['Directional', '$10,400', '+$400', '+4.00%', 'up', '/floors/directional']);
    assert.deepStrictEqual([m.pnl, m.tone], ['−$100', 'down']);
    assert.strictEqual(d.doing, '1 of 2 agents hold a strategy');
    assert.deepStrictEqual(d.agents.map((a) => [a.name, a.worth, a.pnl, a.pct, a.doing, a.href]), [
      ['Top 1', '$6,000', '+$500', '+10.00%', 'trend 1d', '/traders/d1'],
      ['Momentum', '$4,400', '−$100', '−2.00%', 'In cash', '/traders/d2'],
    ]);
  });

  test('several holdings show their shares, and a sliver is left out', () => {
    const held = [['trend 1d', 0.6], ['hourly', 0.4], ['breakout', 0.0001]].map(([n, w]) => ({ strategy_id: n, strategy_name: n, weight: w }));
    const d = [{ id: 'directional', traders_list: [trader('d1', 'X', 1, 1, held)] }] as unknown as FloorDetail[];
    assert.strictEqual(fundPageView(data({ details: d })).floors[0].agents[0].doing, '60% trend 1d, 40% hourly');
  });

  test('a floor whose agents did not load still shows; an older server has no agent dollars', () => {
    const v = fundPageView(data({ details: [] }));
    assert.deepStrictEqual(v.floors[0].agents, []);
    assert.strictEqual(v.floors[0].doing, '');
    const old = [{ id: 'directional', traders_list: [{ ...trader('d1', 'X', 1, 1), pnl: undefined }] }] as unknown as FloorDetail[];
    assert.strictEqual(fundPageView(data({ details: old })).floors[0].agents[0].pnl, '—');
  });

  test('the agents in training, in one line', () => {
    assert.strictEqual(fundPageView(data()).lab, '60 more agents are training in the lab; 2 have graduated.');
    assert.strictEqual(fundPageView(data({ fund: fund({ lab: { enabled: false } as Fund['lab'] }) })).lab, 'The lab is off, so no new agents are training.');
  });
});

test('the chart sets the fund beside the same money in bitcoin', () => {
  const c = fundPageView(data()).chart!;
  assert.deepStrictEqual(c.series.map((s) => s.label), ['Same money in bitcoin', 'Your fund']);
  assert.strictEqual(c.format, 'money');
});
