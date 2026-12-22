import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { Alert, Directive, FloorSummary, Indicator } from '../../contract/types.ts';
import {
  activeDirectiveCount,
  floorLine,
  hasCritical,
  indicatorView,
  openAlerts,
  statusLabel,
  trendView,
} from '../src/services/ceo-view.ts';

const ind = (over: Partial<Indicator> = {}): Indicator => ({
  key: 'runway',
  label: 'Runway',
  value: 14,
  value_text: '14 months (8 to 24)',
  detail: 'P(close within 12 months) 18%',
  status: 'ok',
  trend: 'up',
  better: 'up',
  paper: true,
  glossary: 'runway',
  link: '/ceo/runway',
  ...over,
});

const alert = (over: Partial<Alert>): Alert => ({
  id: 1,
  ts: '2026-12-16T00:00:00Z',
  level: 'warn',
  indicator: null,
  message: 'm',
  cleared_at: null,
  ...over,
});

describe('statusLabel', () => {
  test('a word for each status, so colour is never the only signal', () => {
    assert.strictEqual(statusLabel('ok'), 'On track');
    assert.strictEqual(statusLabel('warn'), 'Watch');
    assert.strictEqual(statusLabel('critical'), 'Critical');
    assert.strictEqual(statusLabel('unknown'), 'Unknown');
  });
});

describe('trendView', () => {
  test('the arrow follows the number, the colour whether that is the better way', () => {
    assert.deepStrictEqual(trendView('up', 'up'), { arrow: '↑', tone: 'good', text: 'up since the previous day (better)' });
    assert.deepStrictEqual(trendView('up', 'down'), { arrow: '↑', tone: 'bad', text: 'up since the previous day (worse)' });
    assert.deepStrictEqual(trendView('down', 'down'), { arrow: '↓', tone: 'good', text: 'down since the previous day (better)' });
    assert.deepStrictEqual(trendView('down', 'up'), { arrow: '↓', tone: 'bad', text: 'down since the previous day (worse)' });
    assert.deepStrictEqual(trendView('flat', 'up'), { arrow: '→', tone: 'neutral', text: 'unchanged since the previous day' });
  });

  test('no previous day: no arrow, and it says so', () => {
    assert.deepStrictEqual(trendView(null, 'up'), { arrow: '', tone: 'neutral', text: 'no previous day to compare' });
  });
});

describe('indicatorView', () => {
  test('carries what the tile shows', () => {
    const v = indicatorView(ind());
    assert.strictEqual(v.key, 'runway');
    assert.strictEqual(v.label, 'Runway');
    assert.strictEqual(v.valueText, '14 months (8 to 24)');
    assert.strictEqual(v.detail, 'P(close within 12 months) 18%');
    assert.strictEqual(v.status, 'ok');
    assert.strictEqual(v.statusLabel, 'On track');
    assert.strictEqual(v.trend.arrow, '↑');
    assert.strictEqual(v.trend.tone, 'good');
    assert.strictEqual(v.paper, true);
    assert.strictEqual(v.glossary, 'runway');
    assert.strictEqual(v.link, '/ceo/runway');
  });

  test('a missing value says unknown, never zero, and keeps the reason', () => {
    const v = indicatorView(ind({ value: null, value_text: '', status: 'unknown', detail: 'no forecast has run yet' }));
    assert.strictEqual(v.valueText, 'unknown');
    assert.strictEqual(v.detail, 'no forecast has run yet');
    const w = indicatorView(ind({ value: null, value_text: '  ', status: 'unknown', detail: '' }));
    assert.strictEqual(w.valueText, 'unknown');
    assert.strictEqual(w.detail, 'The server gave no reason.');
  });

  test('an unexpected status reads as unknown', () => {
    const v = indicatorView(ind({ status: 'bogus' as Indicator['status'] }));
    assert.strictEqual(v.status, 'unknown');
  });
});

describe('openAlerts', () => {
  test('open only, critical first, then newest first', () => {
    const list = [
      alert({ id: 1, level: 'warn', ts: '2026-12-16T03:00:00Z' }),
      alert({ id: 2, level: 'critical', ts: '2026-12-15T00:00:00Z' }),
      alert({ id: 3, level: 'warn', ts: '2026-12-16T05:00:00Z' }),
      alert({ id: 4, level: 'critical', ts: '2026-12-16T01:00:00Z' }),
      alert({ id: 5, level: 'critical', ts: '2026-12-16T09:00:00Z', cleared_at: '2026-12-16T10:00:00Z' }),
    ];
    assert.deepStrictEqual(openAlerts(list).map((a) => a.id), [4, 2, 3, 1]);
  });

  test('does not reorder the list it was given', () => {
    const list = [alert({ id: 1 }), alert({ id: 2, level: 'critical' })];
    openAlerts(list);
    assert.deepStrictEqual(list.map((a) => a.id), [1, 2]);
  });

  test('hasCritical is true only for an open critical alert', () => {
    assert.strictEqual(hasCritical([alert({ level: 'warn' })]), false);
    assert.strictEqual(hasCritical([alert({ level: 'critical', cleared_at: '2026-12-16T00:00:00Z' })]), false);
    assert.strictEqual(hasCritical([alert({ level: 'critical' })]), true);
  });
});

describe('floorLine', () => {
  const floor = (over: Partial<FloorSummary> = {}): FloorSummary => ({
    id: 'directional',
    name: 'Directional',
    description: '',
    rank: 1,
    capital: 20000,
    equity_now: 19500,
    forward: { days: 13, return_pct: -2.5, sharpe: null, max_drawdown: 0.08, vs_benchmark_pct: 1.2, trades: 4 },
    strategies: 2,
    active_strategies: 2,
    traders: 3,
    best_strategy: null,
    spark: [],
    ...over,
  });

  test('one line: rank, equity, forward return, drawdown, link', () => {
    const l = floorLine(floor());
    assert.strictEqual(l.name, 'Directional');
    assert.strictEqual(l.href, '/floors/directional');
    assert.strictEqual(l.rank, '#1');
    assert.strictEqual(l.equity, '$19,500');
    assert.strictEqual(l.ret, '−2.50%');
    assert.strictEqual(l.tone, 'down');
    assert.strictEqual(l.drawdown, '8.00%');
    assert.strictEqual(l.days, '13 forward days');
  });

  test('unranked, and no return yet', () => {
    const l = floorLine(floor({ rank: null, forward: { days: 0, return_pct: null, sharpe: null, max_drawdown: null, vs_benchmark_pct: null, trades: 0 } }));
    assert.strictEqual(l.rank, 'unranked');
    assert.strictEqual(l.ret, '—');
    assert.strictEqual(l.tone, 'flat');
    assert.strictEqual(l.days, 'no forward day yet');
  });
});

describe('activeDirectiveCount', () => {
  const d = (over: Partial<Directive>): Directive => ({
    type: 'note',
    scope_kind: 'fund',
    scope_id: null,
    params: {},
    reason: 'r',
    expires_at: null,
    id: 1,
    issued_at: '2026-12-16T00:00:00Z',
    revoked_at: null,
    active: true,
    enforced: false,
    summary: 's',
    ...over,
  });

  test('counts active directives and open breaches', () => {
    const state = {
      directives: [d({ id: 1 }), d({ id: 2, active: false, revoked_at: '2026-12-16T01:00:00Z' }), d({ id: 3, enforced: true })],
      breaches: [
        { id: 1, directive_id: 3, ts: '2026-12-16T00:00:00Z', message: 'x', cleared_at: null },
        { id: 2, directive_id: 3, ts: '2026-12-15T00:00:00Z', message: 'y', cleared_at: '2026-12-15T05:00:00Z' },
      ],
    };
    assert.deepStrictEqual(activeDirectiveCount(state), { active: 2, enforced: 1, openBreaches: 1 });
  });
});
