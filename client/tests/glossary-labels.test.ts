import { test } from 'node:test';
import assert from 'node:assert';
import { LABEL_KEYS, annotate, isPlainLabel, keyForLabel } from '../src/services/glossary-labels.ts';

test('labels map to glossary keys, whatever their case and spacing', () => {
  assert.strictEqual(keyForLabel('Max DD'), 'max_drawdown');
  assert.strictEqual(keyForLabel('  max   dd '), 'max_drawdown');
  assert.strictEqual(keyForLabel('Forward paper · decides rank'), 'forward_paper');
  assert.strictEqual(keyForLabel('Sharpe'), 'sharpe');
  assert.strictEqual(keyForLabel('Something new'), null);
});

test('the indicators the pages show all have a key', () => {
  for (const label of ['Sharpe', 'Deflated', 'Return', 'vs buy & hold', 'Days', 'Traders', 'Status', 'Style',
    'Share', 'Unrealised P&L', 'Leverage', 'Price age', 'Best validation Sharpe', 'Compute share', 'Archive']) {
    assert.ok(keyForLabel(label), label);
  }
  assert.ok(Object.keys(LABEL_KEYS).length > 80);
});

test('names, dates and raw parameter names need no bubble', () => {
  for (const label of ['Date', 'Side', 'splits.train', 'fee', 'trial_days', '']) assert.ok(isPlainLabel(label), label);
  assert.ok(!isPlainLabel('Sharpe'));
});

test('annotate gives every known label its key and focus, and leaves explicit keys alone', () => {
  const made: Array<Record<string, string>> = [];
  const el = (text: string, glossary?: string) => {
    const attrs: Record<string, string> = {};
    const node = {
      dataset: glossary ? { glossary } : ({} as Record<string, string>),
      firstChild: { nodeType: 3, textContent: text },
      textContent: text,
      hasAttribute: (n: string) => n in attrs,
      setAttribute: (n: string, v: string) => {
        attrs[n] = v;
      },
    };
    made.push(attrs);
    return node;
  };
  const els = [el('Max DD'), el('Date'), el('Sharpe', 'forward_sharpe'), el('Unknown thing')];
  const missing = annotate(els as never);
  assert.strictEqual(els[0].dataset.glossary, 'max_drawdown');
  assert.strictEqual(made[0].tabindex, '0');
  assert.strictEqual(els[1].dataset.glossary, undefined);
  assert.strictEqual(els[2].dataset.glossary, 'forward_sharpe');
  assert.deepStrictEqual(missing, ['Unknown thing']);
});
