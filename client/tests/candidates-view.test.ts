import { test } from 'node:test';
import assert from 'node:assert';
import type { LabCandidateRow } from '../../contract/types.ts';
import { candidatesQuery, candidateRow, pageInfo, strategiesPageTitle, PAGE_SIZE } from '../src/services/candidates-view.ts';

test('a page of a long list: its range, and where previous and next go', () => {
  assert.deepStrictEqual(pageInfo(2345, 0, 100), { from: 1, to: 100, total: 2345, prev: null, next: 100, page: 1, pages: 24 });
  assert.deepStrictEqual(pageInfo(2345, 2300, 100), { from: 2301, to: 2345, total: 2345, prev: 2200, next: null, page: 24, pages: 24 });
  assert.deepStrictEqual(pageInfo(0, 0, 100), { from: 0, to: 0, total: 0, prev: null, next: null, page: 1, pages: 1 });
  assert.strictEqual(PAGE_SIZE, 100);
});

test('the first page of strategies is the top 100; later pages say which', () => {
  assert.strictEqual(strategiesPageTitle(0, 100, 3), 'Leaderboard');
  assert.strictEqual(strategiesPageTitle(0, 100, 2345), 'Top 100');
  assert.strictEqual(strategiesPageTitle(100, 100, 2345), 'Strategies 101–200');
});

test('the candidates query keeps only what is set', () => {
  assert.strictEqual(candidatesQuery({}), 'sort=validation&limit=100&offset=0');
  assert.strictEqual(
    candidatesQuery({ room: 'room-1', family: '', show: 'validated', sort: 'train', offset: 200 }),
    'room=room-1&validated=true&sort=train&limit=100&offset=200'
  );
  assert.strictEqual(candidatesQuery({ show: 'tested' }), 'tested=true&sort=validation&limit=100&offset=0');
});

const row = (over: Partial<LabCandidateRow> = {}): LabCandidateRow => ({
  id: 42,
  agent_id: 'r1-0007',
  room_id: 'room-1',
  family: 'breakout',
  params_summary: 'lookback=20 · k=1.5',
  symbols: ['BTCUSDT', 'ETHUSDT'],
  train_sharpe: 1.234,
  validation_sharpe: null,
  evaluations: 1,
  tested: false,
  graduated: false,
  strategy_id: null,
  created_at: '2026-12-16T09:00:00+00:00',
  ...over,
});

test('a candidate row: backtest numbers, its stage, and where it links', () => {
  const r = candidateRow(row());
  assert.strictEqual(r.href, '/strategies/candidates/42');
  assert.strictEqual(r.name, 'breakout #42');
  assert.strictEqual(r.train, '1.23');
  assert.strictEqual(r.validation, '—');
  assert.strictEqual(r.stage, 'trained');
  assert.strictEqual(r.symbols, 'BTCUSDT, ETHUSDT');
  assert.strictEqual(candidateRow(row({ validation_sharpe: 0.5 })).stage, 'validated');
  assert.strictEqual(candidateRow(row({ validation_sharpe: 1.5, tested: true })).stage, 'failed the gate');
  const g = candidateRow(row({ validation_sharpe: 1.5, tested: true, graduated: true, strategy_id: 'breakout-r1-0007' }));
  assert.strictEqual(g.stage, 'graduated');
  assert.strictEqual(g.strategyHref, '/strategies/breakout-r1-0007');
});
