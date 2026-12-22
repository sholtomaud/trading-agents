import { test, expect, type Page } from '@playwright/test';
import type { FloorRisk } from '../../contract/types.ts';
import { expectNoOverflow, open } from './page-helpers.ts';

// The first panel of a floor's page: what it holds, what that risks and how it is hedged. On the
// golden fixtures nothing is ranked yet, so the floors hold nothing; the other cases are made-up
// answers that exercise the panel only.

const panel = (page: Page) => page.getByRole('region', { name: 'Positions, risk and hedging' });

const LONG: FloorRisk = {
  as_of: '2026-12-15', summary: 'Directional has $3,450 in positions against $9,987 of capital, and none of it is hedged.',
  stance: 'unhedged', equity: 9987, in_market: 6900, waiting: 2000, cash: 1087, unknown: 0, gross: 3450, net: 3450,
  leverage: 0.345, hedged_share: 0,
  positions: [{ strategy_id: 'breakout-x', strategy_name: 'breakout · x', traders: 4, symbol: 'SOLUSDT', market: 'perp', side: 'long',
    value: 3450, share: 0.345, entry_time: '2026-12-14T04:00:00Z', entry_price: 57.5, mark_price: 58.09, hedged: false }],
  coins: [{ symbol: 'SOLUSDT', long: 3450, short: 0, net: 3450, hedged: 0, offset: 0 }],
  scenarios: [{ key: 'fall', label: 'Every coin falls 10%', pnl: -345, share: -0.0345 }, { key: 'rise', label: 'Every coin rises 10%', pnl: 345, share: 0.0345 }],
  hedging: 'This floor does not hedge.', remaining: [], controls: ['Traders drop a strategy that falls 20%.'],
  limits: [{ key: 'drawdown', label: "Fall from the floor's peak", value: 0.0013, limit: 0.1, enforced: false }],
};
const pair = (symbol: string, value: number): FloorRisk['positions'] =>
  (['long', 'short'] as const).map((side) => ({ ...LONG.positions[0], strategy_id: 'carry_btc_eth', strategy_name: 'funding carry BTC+ETH',
    symbol, side, market: side === 'long' ? 'spot' as const : 'perp' as const, value, share: value / 10000, hedged: true, mark_price: null }));
const HEDGED: FloorRisk = {
  ...LONG, stance: 'hedged', summary: 'Its price risk is hedged.', gross: 20000, net: 0, leverage: 2, hedged_share: 1,
  positions: [...pair('BTCUSDT', 5000), ...pair('ETHUSDT', 5000)],
  coins: ['BTCUSDT', 'ETHUSDT'].map((symbol) => ({ symbol, long: 5000, short: 5000, net: 0, hedged: 5000, offset: 0 })),
  scenarios: [{ key: 'fall', label: 'Every coin falls 10%', pnl: 0, share: 0 }, { key: 'rise', label: 'Every coin rises 10%', pnl: 0, share: 0 },
    { key: 'gap', label: 'Futures rise 1% more than the coins they hedge', pnl: -100, share: -0.01 }],
  hedging: 'Each hedged coin is held twice.', remaining: ['Funding: the floor can end up paying.'],
};
const serve = (page: Page, floor: string, json: FloorRisk) => page.route(`**/api/floors/${floor}/risk`, (r) => r.fulfill({ json }));

test('a floor that holds nothing says so', async ({ page }) => {
  await open(page, '/floors/directional');
  await expect(panel(page).getByTestId('stance')).toHaveText('No positions');
  await expect(panel(page).getByTestId('risk-summary')).toContainText('holds no positions');
  await expect(panel(page).getByRole('table')).toHaveCount(0);
});

test('an unhedged floor shows its position, the cost of a fall and that nothing is hedged', async ({ page }) => {
  await serve(page, 'directional', LONG);
  await open(page, '/floors/directional');
  await expect(panel(page).getByTestId('stance')).toHaveText('Not hedged');
  const row = panel(page).getByRole('table', { name: 'Positions held' }).getByRole('row').nth(1);
  await expect(row).toContainText('Long SOL');
  await expect(row).toContainText('$3,450');
  await expect(row.getByRole('link')).toHaveAttribute('href', '/strategies/breakout-x');
  await expect(panel(page).getByRole('group', { name: 'If every coin falls 10%' })).toContainText('−$345');
  await expect(panel(page).getByTestId('hedging')).toHaveText('This floor does not hedge.');
  await expect(panel(page)).toContainText('Watched only');
});

test('a hedged floor shows both sides of each coin and what the hedge leaves', async ({ page }) => {
  await serve(page, 'market_neutral', HEDGED);
  await open(page, '/floors/market_neutral');
  await expect(panel(page).getByTestId('stance')).toHaveText('Hedged');
  await expect(panel(page).getByRole('table', { name: 'Both sides of each coin' }).getByRole('row').nth(1)).toHaveText(/BTC\s*\$5,000\s*\$5,000\s*\$0/);
  await expect(panel(page)).toContainText('What the hedge does not cover');
  // Every label the filled-in panel shows explains itself.
  await page.waitForTimeout(300);
  const bare = await panel(page).locator('th, .label, dt').evaluateAll((els) =>
    els.filter((el) => !(el as HTMLElement).dataset.glossary).map((el) => el.textContent!.trim()));
  expect(bare.filter((t) => !['Opened', 'Opening price', 'Last close'].includes(t))).toEqual([]);
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoOverflow(page);
});

test('when the risk cannot be read the rest of the page still loads', async ({ page }) => {
  await page.route('**/api/floors/directional/risk', (r) => r.fulfill({ status: 500, json: {} }));
  await open(page, '/floors/directional');
  await expect(panel(page).getByTestId('risk-summary')).toContainText('could not be read');
  await expect(page.getByRole('table', { name: /strategy leaderboard$/ })).toBeVisible();
});
