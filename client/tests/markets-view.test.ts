import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { FundRow, MarketsMessage, Mover } from '../../contract/types.ts';
import { PANELS, freshness, panelView, type PanelId } from '../src/services/markets-view.ts';

const mover = (symbol: string, change_24h: number, over: Partial<Mover> = {}): Mover => ({
  symbol, name: `${symbol} Inc`, kind: 'stock', sector: 'Technology', price: 10, change_24h, volume: 1e6, live: true, ...over,
});
const fund = (group: string, symbol: string, month: number | null, over: Partial<FundRow> = {}): FundRow => ({
  group, symbol, name: symbol, price: 1, live: true, paper: false, as_of: null, change_24h: 0.01, change_7d: null, change_30d: month,
  change_1y: null, vs_sp500_30d: month === null ? null : month - 0.03, ...over,
});
const message = (over: Partial<MarketsMessage> = {}): MarketsMessage => ({
  v: 0, ts: '2026-12-23T04:00:00Z', enabled: true,
  sources: [
    { name: 'Binance', state: 'ok', at: '2026-12-23T04:00:00Z', delay: 'live' },
    { name: 'CoinGecko', state: 'ok', at: '2026-12-23T03:59:00Z', delay: 'a minute or two behind' },
  ],
  movers: {
    stocks: { gainers: [mover('JPM', 0.04, { sector: 'Financials' }), mover('AAPL', 0.02, { live: false })], losers: [mover('NVDA', -0.05)] },
    crypto: { gainers: [mover('ZEC', 0.03, { kind: 'crypto', sector: null })], losers: [] },
  },
  sectors: {
    stocks: [{ name: 'Financials', change_24h: 0.015, change_30d: 0.06, up: 1, count: 2, best: 'JPM', worst: 'V' }],
    crypto: [{ name: 'Meme coins', change_24h: -0.01, change_30d: null, up: null, count: null, best: null, worst: null }],
  },
  regions: [{ name: 'Japan', fund: 'EWJ', change_24h: 0.02, change_30d: null }],
  funds: [
    fund('Our fund', 'FUND', null, { paper: true, name: 'Our fund', as_of: '2026-12-22' }),
    fund('Index funds', 'SPY', 0.03),
    fund('Blue chips', 'KO', 0.05),
  ],
  pulse: [
    { key: 'stocks_up', name: 'Shares rising', change_24h: -0.02, up: 26, count: 83 },
    { key: 'BTC', name: 'Bitcoin', change_24h: 0.0267, up: null, count: null },
  ],
  ...over,
});
const symbols = (id: PanelId, scope: string | null, limit?: number) => panelView(id, message(), scope, limit).rows.map((r) => r.label);

describe('panelView', () => {
  test('gainers across every market are merged by size, and each names its sector or market', () => {
    const v = panelView('gainers', message(), 'all');
    assert.deepStrictEqual(v.rows.map((r) => [r.label, r.cells[0].text, r.cells[0].tone]), [
      ['JPM', '+4.00%', 'up'], ['ZEC', '+3.00%', 'up'], ['AAPL', '+2.00%', 'up'],
    ]);
    assert.deepStrictEqual(v.rows.map((r) => r.detail), ['JPM Inc · Financials', 'ZEC Inc · Crypto', 'AAPL Inc · Technology']);
    assert.deepStrictEqual(v.rows.map((r) => r.live), [true, true, false]);
  });

  test('a market can be chosen, and a short panel shows the top rows', () => {
    assert.deepStrictEqual(symbols('gainers', 'stocks'), ['JPM', 'AAPL']);
    assert.deepStrictEqual(symbols('gainers', 'crypto'), ['ZEC']);
    assert.deepStrictEqual(symbols('gainers', 'all', 1), ['JPM']);
    assert.deepStrictEqual(symbols('losers', 'all'), ['NVDA']);
  });

  test('an unknown scope is the first one', () => assert.deepStrictEqual(symbols('gainers', 'nonsense'), ['JPM', 'ZEC', 'AAPL']));

  test('sectors say how many shares are rising', () => {
    const [r] = panelView('sectors', message(), 'stocks').rows;
    assert.deepStrictEqual([r.label, r.detail, r.cells.map((c) => c.text)], ['Financials', '1 of 2 rising · best JPM', ['+1.50%', '+6.00%']]);
    const [c] = panelView('sectors', message(), 'crypto').rows;
    assert.deepStrictEqual([c.label, c.detail, c.cells.map((x) => x.text)], ['Meme coins', '', ['−1.00%', '—']]);
  });

  test('funds are grouped, ours first and marked paper with its date', () => {
    const v = panelView('funds', message(), null);
    assert.deepStrictEqual(v.rows.map((r) => [r.group, r.label]), [['Our fund', 'Our fund'], ['Index funds', 'SPY'], ['Blue chips', 'KO']]);
    assert.strictEqual(v.rows[0].detail, 'paper, to 2026-12-22');
    assert.deepStrictEqual(v.columns, ['Day', '30 days', 'vs S&P']);
    assert.deepStrictEqual(v.rows[2].cells.map((c) => c.text), ['+1.00%', '+5.00%', '+2.00 pp']);
    assert.deepStrictEqual(symbols('funds', null, 6), ['Our fund', 'SPY']);   // the margin keeps to our fund and the index funds
  });

  test('the pulse shows how many are rising, and the gauges', () => {
    assert.deepStrictEqual(panelView('pulse', message(), null).rows.map((r) => [r.label, r.detail, r.cells[0].text]), [
      ['Shares rising', 'average −2.00%', '26 of 83'], ['Bitcoin', '', '+2.67%'],
    ]);
  });

  test('every column has a definition', () => {
    for (const p of PANELS) {
      const v = panelView(p.id, message(), null);
      assert.strictEqual(v.definitions.filter(Boolean).length, v.columns.length, p.id);
    }
  });

  test('regions name the fund they are read from', () => {
    assert.strictEqual(panelView('regions', message(), null).rows[0].detail, 'EWJ');
  });

  test('an empty board says it is waiting', () => {
    const m = message({ regions: [] });
    assert.match(panelView('regions', m, null).empty, /No prices yet/);
  });

  test('every panel has a title and says what it measures', () => {
    for (const p of PANELS) assert.ok(p.title && p.about.length > 20, p.id);
  });
});

describe('freshness', () => {
  test('live, delayed, or disconnected', () => {
    assert.deepStrictEqual(freshness(message(), true), { text: 'Live', state: 'live' });
    const down = message({ sources: [{ name: 'Binance', state: 'down', at: null, delay: 'live' }, message().sources[1]] });
    assert.deepStrictEqual(freshness(down, true), { text: 'A minute or two behind', state: 'delayed' });
    const none = message({ sources: [{ name: 'Binance', state: 'waiting', at: null, delay: 'live' }, { name: 'CoinGecko', state: 'down', at: null, delay: '' }] });
    assert.deepStrictEqual(freshness(none, true), { text: 'Prices not arriving', state: 'down' });
    assert.deepStrictEqual(freshness(message(), false), { text: 'Reconnecting, prices not live', state: 'down' });
    assert.deepStrictEqual(freshness(null, false), { text: 'Connecting', state: 'delayed' });
  });
});
