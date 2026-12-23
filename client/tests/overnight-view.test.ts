import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { Overnight } from '../../contract/types.ts';
import { checksHtml, fallChart, recapHtml, valueChart, verdictHtml, worstHtml } from '../src/services/overnight-view.ts';

const doc = (over: Partial<Overnight> = {}): Overnight => ({
  at: '2026-12-22T22:00:00Z',
  as_of: '2026-12-21',
  verdict: { status: 'warn', text: 'Turn the live desk on <now>.' },
  checks: [
    { key: 'host', label: 'Where it runs', status: 'info', text: 'This computer (127.0.0.1).', fix: null },
    { key: 'strategies', label: 'Strategies', status: 'warn', text: 'The live desk is off.', fix: 'Turn the live desk on <now>.' },
    { key: 'prices', label: 'Prices', status: 'warn', text: 'Late.', fix: 'Check the feed.' },
    { key: 'alerts', label: 'Alerts', status: 'ok', text: 'None open.', fix: null },
  ],
  worst: { loss: 250, share: 0.0125, room: 140, btc_move: -0.05, text: 'If BTC repeats its worst day…', response: 'At the next daily close…' },
  recap: { since: '2026-12-22T10:00:00Z', text: '1 event in the last 12 hours.', events: [{ ts: '2026-12-22T21:00:00Z', kind: 'position_opened', message: 'Trend bought BTC' }] },
  value: [
    { date: '2026-12-20', fund: 20000, btc: 20000 },
    { date: '2026-12-21', fund: 20100, btc: 19000 },
  ],
  drawdown: [
    { date: '2026-12-20', fall: 0 },
    { date: '2026-12-21', fall: 0.01 },
  ],
  limit: 0.1,
  ...over,
});

describe('verdictHtml', () => {
  test('the verdict sentence, escaped, with its status, and how many other things need a look', () => {
    const html = verdictHtml(doc());
    assert.ok(html.includes('data-status="warn"'));
    assert.ok(html.includes('Turn the live desk on &lt;now&gt;.'));
    assert.ok(html.includes('1 more thing to check below'));
  });
  test('nothing else to check says nothing more', () => {
    const d = doc({ verdict: { status: 'ok', text: 'Safe to sleep.' }, checks: doc().checks.filter((c) => c.status !== 'warn') });
    assert.ok(!verdictHtml(d).includes('more thing'));
  });
});

describe('checksHtml', () => {
  test('a row per check with its status and label', () => {
    const html = checksHtml(doc().checks);
    assert.strictEqual((html.match(/<div class="night-check"/g) ?? []).length, 4);
    assert.ok(html.includes('<dt>Strategies</dt>'));
    assert.ok(html.includes('data-status="warn"'));
  });
});

describe('worstHtml and recapHtml', () => {
  test('worst night text and what the traders do', () => {
    const html = worstHtml(doc().worst);
    assert.ok(html.includes('If BTC repeats'));
    assert.ok(html.includes('At the next daily close'));
  });
  test('recap lists events', () => {
    const html = recapHtml(doc().recap);
    assert.ok(html.includes('Trend bought BTC'));
    assert.ok(html.includes('1 event in the last 12 hours.'));
  });
});

describe('charts', () => {
  test('fund value against the same money held in BTC', () => {
    const c = valueChart(doc());
    assert.strictEqual(c.format, 'money');
    assert.deepStrictEqual(c.series.map((s) => s.key), ['btc', 'fund']);
    assert.deepStrictEqual(c.series[1].points, [['2026-12-20', 20000], ['2026-12-21', 20100]]);
  });
  test('fall from peak as a fraction against the limit drawn as a line', () => {
    const c = fallChart(doc());
    assert.strictEqual(c.format, 'percent');
    const limit = c.series.find((s) => s.key === 'limit')!;
    assert.deepStrictEqual(limit.points.map((p) => p[1]), [-0.1, -0.1]);
    assert.deepStrictEqual(c.series.find((s) => s.key === 'fall')!.points.map((p) => p[1]), [0, -0.01]);
  });
});
