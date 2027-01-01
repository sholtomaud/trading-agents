import { test } from 'node:test';
import assert from 'node:assert';
import { DETAILS, MENU, SEED_TABS, currentDetail, currentTab, currentSeedTab, showsMarketStrip } from '../src/services/nav.ts';

test('the menu is the fund, what trains it, the market, the detail and the settings', () => {
  assert.deepStrictEqual(
    MENU.map((m) => m.label),
    ['Fund', 'Training', 'Markets', 'Details', 'Settings']
  );
  assert.deepStrictEqual(
    DETAILS.map((m) => m.label),
    ['Full report', 'Compare floors', 'Strategies', 'Map', 'Seed trials', 'Events']
  );
  // The seed trials' live floor and risk pages hang under Seed trials, not beside the real floors.
  for (const gone of ['/floor', '/risk']) assert.ok(![...MENU, ...DETAILS].some((m) => m.href === gone), gone);
  for (const m of [...MENU, ...DETAILS]) assert.ok(m.title.length > 20, `${m.label} explains itself on hover`);
});

test('the current tab covers the pages under it', () => {
  for (const p of ['/', '/ceo', '/floors/directional', '/traders/directional-top1']) assert.strictEqual(currentTab(p), '/', p);
  for (const p of ['/trainees', '/trainees/r1-0001', '/simulations/1/2']) assert.strictEqual(currentTab(p), '/trainees', p);
  for (const p of ['/markets', '/markets/sectors']) assert.strictEqual(currentTab(p), '/markets', p);
  assert.strictEqual(currentTab('/ceo/settings?form=costs'), '/ceo/settings');
  assert.strictEqual(currentTab('/nowhere'), null);
});

test('everything under Details has its own sub-tab too', () => {
  for (const [path, detail] of [
    ['/details', '/details'],
    ['/ceo/treasury', '/details'],
    ['/ceo/runway', '/details'],
    ['/ceo/directives', '/details'],
    ['/floors', '/floors'],
    ['/strategies/lab-12', '/strategies'],
    ['/strategies/candidates/7', '/strategies'],
    ['/map', '/map'],
    // The seed trials' pages: the overview, one trial, the live floor and their risk.
    ['/trials', '/trials'],
    ['/trials/hourly_5x', '/trials'],
    ['/floor', '/trials'],
    ['/risk', '/trials'],
    ['/events?limit=5', '/events'],
  ]) {
    assert.strictEqual(currentTab(path), '/details', path);
    assert.strictEqual(currentDetail(path), detail, path);
  }
  for (const p of ['/', '/ceo', '/floors/directional', '/ceo/settings', '/nowhere']) assert.strictEqual(currentDetail(p), null, p);
});

test('the price tape and clocks stay off the pages about the fund itself', () => {
  for (const p of ['/', '/ceo', '/floors/directional', '/trainees', '/ceo/settings']) assert.strictEqual(showsMarketStrip(p), false, p);
  for (const p of ['/markets', '/details', '/strategies', '/trials', '/nowhere']) assert.strictEqual(showsMarketStrip(p), true, p);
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
