// The velez-agent PaperTrialFixtures (forward paper-trial output from 2026-12-08, complete days
// up to 2026-12-07), converted to the contract's Trial objects as the server would send them.
// Used by the ported PaperTrial tests.
import type { Trial } from '../../../contract/types.ts';

const base = {
  frozen_on: '2026-12-02',
  planned_days: 90,
  caveat: null,
  status: 'running',
  start_capital: 10000,
  data_as_of: '2026-12-07',
  estimated: false,
} as const;

export const carry: Trial = {
  ...base,
  id: 'carry_btc_eth',
  name: 'funding carry BTC+ETH',
  engine: 'carry',
  bar: null,
  frozen_on: '2026-12-07',
  trial_start: '2026-12-07',
  why: 'Only design in this project that stayed profitable out of sample after fees.',
  caveat:
    'Market-neutral carry, not a directional edge. It earned 40% in 2021 and 13% in 2024, but only about 5% in 2025 and 2% in 2026 to date, roughly what cash pays. Exchange risk (funds held on one exchange) is not in these numbers.',
  estimated: true,
  equity: [
    ['2026-12-06', 10000.0],
    ['2026-12-07', 9980.7],
  ],
  benchmark: {
    name: 'BTC buy-and-hold',
    equity: [
      ['2026-12-06', 10000.0],
      ['2026-12-07', 10215.24],
    ],
  },
  open_positions: [
    {
      trial_id: 'carry_btc_eth',
      index: 0,
      symbol: 'BTC',
      entry_time: '2026-12-06T23:59:00Z',
      exit_time: null,
      side: 'long spot / short perp',
      entry_price: 46428.74,
      exit_price: null,
      notional: 5000.0,
      fee: 19.0,
      pnl: null,
    },
    {
      trial_id: 'carry_btc_eth',
      index: 1,
      symbol: 'ETH',
      entry_time: '2026-12-06T23:59:00Z',
      exit_time: null,
      side: 'long spot / short perp',
      entry_price: 1431.96,
      exit_price: null,
      notional: 5000.0,
      fee: 19.0,
      pnl: null,
    },
  ],
  trade_count: 2,
  fees_paid: 38,
};

export const hourly: Trial = {
  ...base,
  id: 'hourly_5x',
  name: 'velez-agent hourly 5x',
  engine: 'velez_gate',
  bar: '1h',
  trial_start: '2026-12-02',
  why: 'Best test result of the open search (1h bars, 5x, all inputs).',
  equity: [
    ['2026-12-02', 10000.0],
    ['2026-12-03', 10000.0],
    ['2026-12-04', 10000.0],
    ['2026-12-05', 10000.0],
    ['2026-12-06', 9890.62],
    ['2026-12-07', 10245.72],
  ],
  benchmark: {
    name: 'BTC buy-and-hold',
    equity: [
      ['2026-12-02', 9844.66],
      ['2026-12-03', 8828.76],
      ['2026-12-04', 7600.46],
      ['2026-12-05', 7196.0],
      ['2026-12-06', 7755.6],
      ['2026-12-07', 7922.53],
    ],
  },
  open_positions: [
    {
      trial_id: 'hourly_5x',
      index: 0,
      symbol: 'BTCUSDT',
      entry_time: '2026-12-06T16:00:00Z',
      exit_time: null,
      side: 'long',
      entry_price: 46689.86,
      exit_price: null,
      notional: 16590.89,
      fee: 16.59,
      pnl: null,
    },
  ],
  trade_count: 1,
  fees_paid: 16.59,
};

export const trend: Trial = {
  ...base,
  id: 'trend_1d',
  name: 'trend 1d (BTC or cash)',
  engine: 'trend',
  bar: '1d',
  trial_start: '2026-12-02',
  why: 'Slow redesign: daily trend + volatility target, no leverage.',
  equity: [
    ['2026-12-02', 10000.0],
    ['2026-12-03', 10000.0],
    ['2026-12-04', 10000.0],
    ['2026-12-05', 10000.0],
    ['2026-12-06', 10000.0],
    ['2026-12-07', 10000.0],
  ],
  benchmark: {
    name: 'BTC buy-and-hold',
    equity: [
      ['2026-12-02', 10000.0],
      ['2026-12-03', 8968.07],
      ['2026-12-04', 7720.39],
      ['2026-12-05', 7309.55],
      ['2026-12-06', 7877.98],
      ['2026-12-07', 8047.54],
    ],
  },
  open_positions: [],
  trade_count: 0,
  fees_paid: 0,
};

/** The same three trials before their first complete day (the Swift `includeRuns: false` case). */
export function waiting(trial: Trial): Trial {
  return {
    ...trial,
    status: 'waiting',
    equity: [],
    benchmark: null,
    open_positions: [],
    trade_count: 0,
    fees_paid: 0,
    data_as_of: null,
    estimated: false,
  };
}

export const trials: Trial[] = [carry, hourly, trend];
