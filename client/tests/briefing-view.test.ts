import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { Briefing, Fund, Indicator } from '../../contract/types.ts';
import { briefingHtml, sharpeTile } from '../src/services/briefing-view.ts';
import { fundTiles } from '../src/services/page-views.ts';
import { indicatorView } from '../src/services/ceo-view.ts';
import { isPlainLabel } from '../src/services/glossary-labels.ts';

const brief: Briefing = {
  as_of: '2026-12-21',
  summary: 'Paper fund, day 21: 8% in the market, the rest in cash; down $13 since it started.',
  days: 21,
  judge_days: 90,
  in_market_share: 0.08,
  lines: [
    { key: 'position', title: 'Where the money is', text: '8% of the fund is in <the> market.', link: '/floors/directional' },
    { key: 'freshness', title: 'How fresh this is', text: 'Marked to the close of Dec 21.', link: null },
  ],
};

describe('briefingHtml', () => {
  test('the summary leads, then each line under its title, escaped, with a link when there is one', () => {
    const html = briefingHtml(brief);
    assert.ok(html.indexOf(brief.summary) < html.indexOf('Where the money is'));
    assert.ok(html.includes('<dt>Where the money is</dt>'));
    assert.ok(html.includes('8% of the fund is in &lt;the&gt; market.'));
    assert.ok(html.includes('href="/floors/directional"'));
    assert.strictEqual((html.match(/href=/g) ?? []).length, 1);
    assert.ok(html.includes('data-key="freshness"'));
  });

  test('no briefing says so rather than showing nothing', () => {
    assert.ok(briefingHtml(null).includes('not available'));
    assert.ok(briefingHtml(undefined).includes('not available'));
  });
});

describe('sharpeTile', () => {
  test('before the judging period it says too early and how far along, not a number', () => {
    assert.deepStrictEqual(sharpeTile(-6.17, 21, 90), { value: 'Too early', sub: '21 of 90 forward days', early: true });
  });
  test('after it, the number', () => {
    assert.deepStrictEqual(sharpeTile(1.234, 120, 90), { value: '1.23', sub: 'annualised, 120 forward days', early: false });
  });
  test('without a judging period from the server, the number as before', () => {
    assert.strictEqual(sharpeTile(1.234, 20, undefined).value, '1.23');
  });
});

describe('fundTiles with a judging period', () => {
  test('the Sharpe tile reads too early on 21 days', () => {
    const forward = { days: 21, return_pct: -0.07, sharpe: -6.17, max_drawdown: 0.0007, vs_benchmark_pct: null, trades: 0 };
    const f = { as_of: '2026-12-21', capital: 20000, equity_now: 19987, forward, floors: [], curves: [], top_strategies: [],
      lab: { enabled: false, agents: 0, searching: 0, evaluating: 0, graduated: 0, trials: 0, workers: 0, discovered_7d: 0 },
      tuning: [], judge_days: 90 } as Fund;
    const t = fundTiles(f).find((x) => x.label === 'Forward Sharpe')!;
    assert.strictEqual(t.value, 'Too early');
    assert.strictEqual(t.sub, '21 of 90 forward days');
  });
});

describe('indicatorView with a status text', () => {
  test('the server\'s word replaces the generic one', () => {
    const i = { key: 'return_vs_benchmark', label: 'Return after costs vs benchmark', value: 23.5,
      value_text: 'Fund −0.1% vs BTC −23.6%', detail: 'Too early', status: 'unknown', status_text: 'Too early',
      trend: null, better: 'up', paper: true, glossary: 'return_vs_benchmark', link: '/' } as Indicator;
    assert.strictEqual(indicatorView(i).statusLabel, 'Too early');
    assert.strictEqual(indicatorView({ ...i, status_text: null }).statusLabel, 'Unknown');
  });
});

describe('briefing titles', () => {
  test('are plain headings, so the glossary check does not ask for a definition', () => {
    for (const t of ['Where the money is', 'Last decision', 'Why it is quiet', 'How it is doing', 'How fresh this is']) {
      assert.ok(isPlainLabel(t), t);
    }
  });
});
