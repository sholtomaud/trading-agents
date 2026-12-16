import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { Event, Status } from '../../contract/types.ts';
import {
  kpis,
  dayProgress,
  positionRows,
  recentActivity,
  tickerPrice,
  connectionLabel,
  markedToLine,
} from '../src/services/home-view.ts';
import { carry, hourly, trend, trials, waiting } from './fixtures/paper-trials.ts';

const status: Status = {
  version: '0.1.0',
  mode: 'paper',
  started_at: '2026-12-16T00:00:00Z',
  data_as_of: '2026-12-07',
  feed: 'ok',
  next_refresh_at: null,
};

describe('KPI row', () => {
  test('paper P&L, trials running, open positions and data as of, with results', () => {
    const [pnl, running, open, asOf] = kpis(trials, status);
    assert.deepStrictEqual(pnl, {
      label: 'Paper P&L',
      value: '+$226',
      sub: '+0.75% on $30,000 paper capital',
      tone: 'up',
    });
    assert.deepStrictEqual(running, {
      label: 'Trials running',
      value: '3',
      sub: 'real Binance data, after freeze',
      tone: 'flat',
    });
    assert.deepStrictEqual(open, {
      label: 'Open paper positions',
      value: '3',
      sub: 'across 2 trials',
      tone: 'flat',
    });
    assert.deepStrictEqual(asOf, { label: 'Data as of', value: '2026-12-07', sub: 'feed ok', tone: 'flat' });
  });

  test('before the first complete day', () => {
    const [pnl, running, open, asOf] = kpis(trials.map(waiting), { ...status, data_as_of: null });
    assert.strictEqual(pnl.value, '—');
    assert.strictEqual(pnl.sub, 'no completed day yet');
    assert.strictEqual(pnl.tone, 'flat');
    assert.strictEqual(running.value, '3');
    assert.strictEqual(running.sub, '3 waiting for first full day');
    assert.strictEqual(open.value, '0');
    assert.strictEqual(open.sub, 'all trials flat or in cash');
    assert.strictEqual(asOf.value, '—');
  });

  test('a losing portfolio is down', () => {
    const losing = { ...hourly, equity: [['2026-12-01', 10000], ['2026-12-02', 9000]] as [string, number][] };
    assert.strictEqual(kpis([losing], status)[0].tone, 'down');
    assert.strictEqual(kpis([losing], status)[0].value, '−$1,000');
  });

  test('a lagging feed and no status', () => {
    assert.strictEqual(kpis(trials, { ...status, feed: 'lagging' })[3].sub, 'feed lagging');
    assert.strictEqual(kpis([], null)[3].value, '—');
    assert.strictEqual(kpis([trend], status)[2].sub, 'all trials flat or in cash');
    assert.strictEqual(kpis([hourly], status)[2].sub, 'across 1 trial');
  });
});

describe('day progress', () => {
  test('days elapsed of planned, as a label and a fraction', () => {
    assert.deepStrictEqual(dayProgress(hourly), { label: 'Day 5 of 90', fraction: 5 / 90 });
    assert.deepStrictEqual(dayProgress(carry), { label: 'Day 1 of 90', fraction: 1 / 90 });
    assert.deepStrictEqual(dayProgress(waiting(carry)), { label: 'Day 0 of 90', fraction: 0 });
  });

  test('never past the end', () => {
    assert.strictEqual(dayProgress({ ...hourly, planned_days: 3 }).fraction, 1);
    assert.strictEqual(dayProgress({ ...hourly, planned_days: 0 }).fraction, 0);
  });
});

describe('open positions', () => {
  test('one row per position, in trial order, with its detail line', () => {
    const rows = positionRows(trials);
    assert.deepStrictEqual(
      rows.map((r) => [r.trial, r.detail, r.side]),
      [
        ['funding carry BTC+ETH', 'BTC · entry $46,429 · $5,000 notional', 'long spot / short perp'],
        ['funding carry BTC+ETH', 'ETH · entry $1,432 · $5,000 notional', 'long spot / short perp'],
        ['velez-agent hourly 5x', 'BTCUSDT · entry $46,690 · $16,591 notional', 'long'],
      ]
    );
    assert.strictEqual(rows[2].tone, 'up');
  });

  test('short sides are down', () => {
    const short = { ...hourly, open_positions: [{ ...hourly.open_positions[0], side: 'short' }] };
    assert.strictEqual(positionRows([short])[0].tone, 'down');
  });
});

describe('recent activity', () => {
  const ev = (seq: number): Event => ({
    seq,
    ts: '2026-12-07T00:00:00Z',
    kind: 'day_closed',
    trial_id: null,
    message: `m${seq}`,
  });

  test('newest first, at most the limit', () => {
    const events = [1, 2, 3, 4, 5].map(ev);
    assert.deepStrictEqual(
      recentActivity(events, 3).map((e) => e.seq),
      [5, 4, 3]
    );
    assert.strictEqual(events[0].seq, 1, 'input untouched');
  });
});

describe('header', () => {
  test('ticker shows a dash until a price arrives', () => {
    assert.strictEqual(tickerPrice({}, 'BTCUSDT'), '—');
    assert.strictEqual(
      tickerPrice({ BTCUSDT: { symbol: 'BTCUSDT', t: '2026-12-16T00:00:00Z', close: 48240.18 } }, 'BTCUSDT'),
      '$48,240.18'
    );
  });

  test('connection label', () => {
    assert.strictEqual(connectionLabel('live', null), 'Live');
    assert.strictEqual(connectionLabel('connecting', null), 'Connecting');
    assert.strictEqual(connectionLabel('offline', 4000), 'Offline · retry in 4 s');
    assert.strictEqual(connectionLabel('offline', null), 'Offline');
  });

  test('marked-to line under the page title', () => {
    assert.strictEqual(markedToLine(trials), 'paper trials marked to the close of 2026-12-07');
    assert.strictEqual(markedToLine(trials.map(waiting)), 'waiting for the first complete day');
    assert.strictEqual(markedToLine([]), '');
  });
});
