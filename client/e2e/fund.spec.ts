import { test, expect, type Page } from '@playwright/test';
import { expectNoOverflow, open } from './page-helpers.ts';

// The fund overview at the top of Home ('/'). The seed trials' content (home.spec.ts) stays below
// it. On the golden fixtures the pool holds the three seed strategies: hourly_5x and trend_1d on
// the Directional floor, carry_btc_eth on Market-neutral.

const fund = (page: Page) => page.getByRole('region', { name: 'The fund' });
const region = (page: Page, name: string) => fund(page).getByRole('region', { name, exact: true });
/** The price tape and clock change with the feed and the time: keep them out of screenshots. */
const mask = (page: Page) => [page.locator('price-ticker'), page.locator('world-clock')];

test.describe('loaded (golden fixtures)', () => {
  test.beforeEach(async ({ page }) => {
    await open(page, '/');
    await expect(fund(page).getByTestId('fund-tiles')).toBeVisible();
  });

  test('the fund first, its recent activity after it', async ({ page }) => {
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Today');
    await expect(fund(page).getByRole('heading', { level: 2 })).toHaveText('The fund');
    await expect(fund(page)).toContainText('forward paper trading');
    await expect(page.getByRole('region', { name: 'Recent activity' })).toBeVisible();
    await expect(page.getByRole('article')).toHaveCount(0); // the seed trials' cards are under Seed trials
  });

  test('fund tiles', async ({ page }) => {
    for (const label of ['Fund equity', 'Forward return', 'Forward Sharpe', 'Max drawdown', 'vs buy & hold']) {
      await expect(fund(page).getByRole('group', { name: label, exact: true })).toBeVisible();
    }
    await expect(fund(page).getByRole('group', { name: 'Fund equity' })).toContainText(/\$[\d,]+/);
  });

  test('both floors side by side, each linking to its page', async ({ page }) => {
    const floors = region(page, 'Floors, ranked');
    await expect(floors.getByRole('group')).toHaveCount(2);
    for (const [name, id] of [
      [/Directional/, 'directional'],
      [/Market-neutral/, 'market_neutral'],
    ] as const) {
      const card = floors.getByRole('group', { name });
      await expect(card).toContainText(/#\d|unranked/);
      await expect(card).toContainText('Equity now');
      await expect(card).toContainText(/\d+ active \/ \d+/);
      await expect(card.getByRole('link', { name })).toHaveAttribute('href', `/floors/${id}`);
    }
  });

  test('a comparison chart, the top strategies, the lab and the gate settings', async ({ page }) => {
    await expect(region(page, 'Floors compared')).toBeVisible();
    const top = region(page, 'Top 5 strategies across floors');
    await expect(top.getByRole('link', { name: 'All strategies →' })).toHaveAttribute('href', '/strategies');
    await expect(region(page, 'Lab pulse').getByRole('link', { name: /agents in training/ })).toHaveAttribute('href', '/trainees');
    const gate = region(page, 'Gate settings (tuned by the bots)').getByRole('table', { name: 'Gate settings' });
    await expect(gate.getByRole('columnheader')).toHaveText(['Setting', 'Value', 'Bounds', 'Set by', 'Why']);
    await expect(gate.getByRole('row')).not.toHaveCount(1);
  });

  test('a floor card opens its floor page', async ({ page }) => {
    await region(page, 'Floors, ranked').getByRole('link', { name: /Market-neutral/ }).click();
    await expect(page).toHaveURL('/floors/market_neutral');
    await expect(page.getByRole('heading', { level: 1 })).toContainText('Market-neutral');
  });

  test('screenshot at 1280 × 800', async ({ page }) => {
    await expect(page).toHaveScreenshot('fund.png', { fullPage: true, mask: mask(page) });
  });

  test('fits a 390 px phone without sideways scrolling', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('fund-390.png', { fullPage: true, mask: mask(page) });
  });
});

test.describe('the pool is not ready', () => {
  test('a 503 says the pool is starting, and recent activity still shows', async ({ page }) => {
    await page.route('**/api/fund', (route) => route.fulfill({ status: 503, json: { detail: 'starting' } }));
    await open(page, '/');
    const message = fund(page).getByTestId('pool-message');
    await expect(message.locator('strong')).toHaveText('The strategy pool is starting');
    await expect(message).toContainText('This page fills in by itself when it is ready.');
    await expect(region(page, 'Floors, ranked')).toBeHidden();
    await expect(page.getByRole('region', { name: 'Recent activity' }).getByRole('listitem')).not.toHaveCount(0);
  });

  test('no server says so', async ({ page }) => {
    await page.route('**/api/fund', (route) => route.abort());
    await open(page, '/');
    await expect(fund(page).getByTestId('pool-message')).toContainText('Server unreachable');
  });
});
