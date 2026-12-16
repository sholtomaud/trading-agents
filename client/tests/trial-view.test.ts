import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { Candidate, Trade } from '../../contract/types.ts';
import { candidateConfig, candidateDetails, tradeRows, trialKpis, trialListRow } from '../src/services/trial-view.ts';
import { carry, hourly, trend, waiting } from './fixtures/paper-trials.ts';

describe('trialKpis', () => {
  test('P&L, vs BTC, max drawdown, fees, trades and days for a trial with results', () => {
    const k = trialKpis({ ...hourly, fees_paid: 126.74, trade_count: 4 });
    assert.deepStrictEqual(
      k.map((x) => x.label),
      ['P&L', 'vs BTC', 'Max drawdown', 'Fees paid', 'Trades', 'Days elapsed']
    );
    assert.strictEqual(k[0].value, '+$246');
    assert.strictEqual(k[0].sub, '+2.46% on $10,000');
    assert.strictEqual(k[0].tone, 'up');
    assert.match(k[1].sub, /^BTC buy-and-hold [+−]\d+\.\d\d%$/);
    assert.strictEqual(k[3].value, '$126.74');
    assert.strictEqual(k[3].sub, '1.27% of start capital');
    assert.strictEqual(k[4].value, '4');
    assert.strictEqual(k[4].sub, '1 open');
    assert.strictEqual(k[5].value, '5 of 90');
    assert.strictEqual(k[5].sub, 'marked to 2026-12-07');
  });

  test('a waiting trial shows dashes, not zeros', () => {
    const k = trialKpis(waiting(trend));
    assert.strictEqual(k[0].value, '—');
    assert.strictEqual(k[0].sub, 'no completed day yet');
    assert.strictEqual(k[1].value, '—');
    assert.strictEqual(k[2].value, '—');
    assert.strictEqual(k[5].value, '0 of 90');
    assert.strictEqual(k[5].sub, 'since 2026-12-02');
  });
});

const trade = (over: Partial<Trade>): Trade => ({
  trial_id: 'hourly_5x',
  index: 0,
  symbol: 'BTCUSDT',
  entry_time: '2026-12-06T16:00:00Z',
  exit_time: '2026-12-08T01:00:00Z',
  side: 'long',
  entry_price: 46689.86,
  exit_price: 46882.99,
  notional: 16590.89,
  fee: 33.18,
  pnl: 35.45,
  ...over,
});

describe('tradeRows', () => {
  test('open positions first, then closed trades newest first', () => {
    const rows = tradeRows([
      trade({ index: 0 }),
      trade({ index: 1, entry_time: '2026-12-09T15:00:00Z', exit_time: '2026-12-10T11:00:00Z', pnl: -753.62 }),
      trade({ index: 2, entry_time: '2026-12-12T03:00:00Z', exit_time: null, exit_price: null, pnl: null }),
    ]);
    assert.deepStrictEqual(
      rows.map((r) => [r.key, r.state]),
      [
        ['hourly_5x:2', 'open'],
        ['hourly_5x:1', 'closed'],
        ['hourly_5x:0', 'closed'],
      ]
    );
  });

  test('formats a closed trade', () => {
    const [r] = tradeRows([trade({ pnl: -753.62 })]);
    assert.deepStrictEqual(r, {
      key: 'hourly_5x:0',
      state: 'closed',
      symbol: 'BTCUSDT',
      side: 'long',
      entry: 'Dec 6 16:00',
      exit: 'Dec 8 01:00',
      entryPrice: '$46,689.86',
      exitPrice: '$46,882.99',
      notional: '$16,591',
      fee: '$33.18',
      pnl: '−$753.62',
      tone: 'down',
    });
  });

  test('an open trade has no exit and no P&L yet', () => {
    const [r] = tradeRows([trade({ exit_time: null, exit_price: null, pnl: null })]);
    assert.strictEqual(r.exit, 'open');
    assert.strictEqual(r.exitPrice, '—');
    assert.strictEqual(r.pnl, '—');
    assert.strictEqual(r.tone, 'flat');
  });
});

const hourlyCandidate: Candidate = {
  id: 'hourly_5x',
  name: 'velez-agent hourly 5x',
  engine: 'velez_gate',
  trial_start: '2026-12-02',
  why: 'Best test result.',
  bar: '1h',
  features: 'all',
  lev: 5.0,
  fee: 0.001,
  splits: { train: ['2020-01-31', '2024-02-07'] },
  test: { sharpe: 1.14 },
  trials: 12000,
  frozen_on: '2026-12-02',
  trial_days: 90,
};

describe('candidate details', () => {
  test('engine, bar, freeze and start dates from the trial', () => {
    assert.deepStrictEqual(candidateDetails(hourly), [
      ['Engine', 'Velez agent (velez_gate)'],
      ['Bar', '1h'],
      ['Frozen on', '2026-12-02'],
      ['Trial start', '2026-12-02'],
      ['Planned days', '90'],
    ]);
    assert.deepStrictEqual(candidateDetails(carry)[1], ['Bar', 'daily marks, no bar']);
  });

  test('config values from the candidate file, nested keys flattened, without test results', () => {
    assert.deepStrictEqual(candidateConfig(hourlyCandidate), [
      ['features', 'all'],
      ['lev', '5'],
      ['fee', '0.001'],
      ['splits.train', '2020-01-31 → 2024-02-07'],
      ['trials', '12000'],
      ['trial_days', '90'],
    ]);
  });

  test('lists of values are joined', () => {
    assert.deepStrictEqual(
      candidateConfig({ id: 'c', name: 'c', engine: 'carry', trial_start: '', why: '', coins: ['BTC', 'ETH'], caveat: 'x' }),
      [['coins', 'BTC, ETH']]
    );
  });
});

describe('trialListRow', () => {
  test('one row of the trials table', () => {
    const r = trialListRow(hourly);
    assert.strictEqual(r.name, 'velez-agent hourly 5x');
    assert.strictEqual(r.href, '/trials/hourly_5x');
    assert.strictEqual(r.engine, 'Velez agent');
    assert.strictEqual(r.status, 'running');
    assert.strictEqual(r.days, '5 of 90');
    assert.strictEqual(r.pnl, '+$246');
    assert.strictEqual(r.ret, '+2.46%');
    assert.strictEqual(r.tone, 'up');
    assert.match(r.vsBtc, /^[+−]\d+\.\d\d%$/);
    assert.match(r.maxDrawdown, /^\d+\.\d\d%$/);
    assert.strictEqual(trialListRow(carry).estimated, true);
  });

  test('a waiting trial has dashes', () => {
    const r = trialListRow(waiting(trend));
    assert.strictEqual(r.status, 'waiting');
    assert.strictEqual(r.pnl, '—');
    assert.strictEqual(r.ret, '—');
    assert.strictEqual(r.vsBtc, '—');
    assert.strictEqual(r.maxDrawdown, '—');
  });
});
