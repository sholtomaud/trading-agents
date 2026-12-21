import { test } from 'node:test';
import assert from 'node:assert';
import { MENU, SEED_TABS, currentTab, currentSeedTab } from '../src/services/nav.ts';

test('the menu follows the fund from the top down, with no tab per older concept', () => {
  assert.deepStrictEqual(
    MENU.map((m) => m.label),
    ['CEO', 'Map', 'Home', 'Directional', 'Market-neutral', 'Strategies', 'Trainees', 'Seed trials', 'Events']
  );
  // The seed trials' live floor and risk pages hang under Seed trials, not beside the real floors.
  for (const gone of ['/floor', '/risk']) assert.ok(!MENU.some((m) => m.href === gone), gone);
  for (const m of MENU) assert.ok(m.title.length > 20, `${m.label} explains itself on hover`);
});

test('the current tab covers the pages under it', () => {
  assert.strictEqual(currentTab('/'), '/');
  assert.strictEqual(currentTab('/ceo/treasury'), '/ceo');
  assert.strictEqual(currentTab('/strategies/lab-12'), '/strategies');
  assert.strictEqual(currentTab('/strategies/candidates/7'), '/strategies');
  assert.strictEqual(currentTab('/floors/directional'), '/floors/directional');
  assert.strictEqual(currentTab('/traders/directional-top1'), null);
  // The seed trials' pages: the overview, one trial, the live floor and their risk.
  for (const p of ['/trials', '/trials/hourly_5x', '/floor', '/risk']) assert.strictEqual(currentTab(p), '/trials', p);
  assert.strictEqual(currentTab('/events?limit=5'), '/events');
  assert.strictEqual(currentTab('/nowhere'), null);
});

test('the seed trials have their own sub-tabs', () => {
  assert.deepStrictEqual(
    SEED_TABS.map((t) => [t.label, t.href]),
    [
      ['Overview', '/trials'],
      ['Live positions', '/floor'],
      ['Risk', '/risk'],
    ]
  );
  assert.strictEqual(currentSeedTab('/trials'), '/trials');
  assert.strictEqual(currentSeedTab('/trials/trend_1d'), '/trials');
  assert.strictEqual(currentSeedTab('/floor'), '/floor');
  assert.strictEqual(currentSeedTab('/risk'), '/risk');
  assert.strictEqual(currentSeedTab('/strategies'), null);
});
