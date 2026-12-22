import { test, expect, type Page } from '@playwright/test';
import { expectNoOverflow, open } from './page-helpers.ts';

// A floor's page, /floors/:id. On the golden fixtures the Directional floor's pool holds the two
// directional seeds (hourly_5x and trend_1d), still short of the days a strategy needs to rank.

const mask = (page: Page) => [page.locator('price-ticker'), page.locator('world-clock')];
const board = (page: Page) => page.getByRole('table', { name: /strategy leaderboard$/ });

test.describe('loaded (golden fixtures)', () => {
  test.beforeEach(async ({ page }) => {
    await open(page, '/floors/directional');
    await expect(board(page)).toBeVisible();
  });

  test('heading, tiles and the floor equity chart', async ({ page }) => {
    await expect(page.getByRole('heading', { level: 1 })).toContainText('Directional');
    await expect(page.getByTestId('subtitle')).toContainText(/Rank \d among floors|Unranked/);
    for (const label of ['Equity now', 'Forward return', 'Sharpe', 'Max drawdown', 'vs buy & hold', 'Strategies', 'Traders']) {
      await expect(page.getByRole('group', { name: label, exact: true })).toBeVisible();
    }
    await expect(page.getByRole('region', { name: 'Floor equity' })).toBeVisible();
    await expect(page.getByRole('navigation').getByRole('link', { name: 'Directional' })).toHaveAttribute('aria-current', 'page');
  });

  test('the leaderboard keeps forward and backtest apart', async ({ page }) => {
    await expect(board(page).getByRole('columnheader', { name: 'Forward paper · decides rank' })).toBeVisible();
    await expect(board(page).getByRole('columnheader', { name: 'Backtest · never ranks' })).toBeVisible();
    await expect(board(page).getByRole('link', { name: /hourly/i })).toHaveAttribute('href', /^\/strategies\//);
    await expect(board(page).getByRole('link', { name: /trend/i }).first()).toHaveAttribute('href', /^\/strategies\//);
  });

  test('an unranked strategy says how far it is through warming up', async ({ page }) => {
    const unranked = board(page).getByRole('row').filter({ hasText: 'Warming up' });
    const n = await unranked.count();
    for (let i = 0; i < n; i++) {
      await expect(unranked.nth(i)).toContainText(/warming up \(\d+\/\d+ days\)/);
      await expect(unranked.nth(i).getByRole('cell').first()).toHaveText('—');
    }
  });

  test('traders and the supervisor rule', async ({ page }) => {
    const traders = page.getByRole('table', { name: 'Traders' });
    await expect(traders.getByRole('columnheader')).toHaveText(['Trader', 'Style', 'Capital', 'Share', 'Equity now', 'Forward return', 'Holdings']);
    await expect(page.getByTestId('supervisor-rule')).not.toBeEmpty();
  });

  test('a trader link opens the trader page', async ({ page }) => {
    const link = page.getByRole('table', { name: 'Traders' }).getByRole('link').first();
    const name = await link.textContent();
    await link.click();
    await expect(page).toHaveURL(/\/traders\//);
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(name!);
  });

  test('screenshot at 1280 × 800', async ({ page }) => {
    await expect(page).toHaveScreenshot('floor-detail.png', { fullPage: true, mask: mask(page) });
  });

  test('fits a 390 px phone without sideways scrolling', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('floor-detail-390.png', { fullPage: true, mask: mask(page) });
  });
});

test.describe('without data', () => {
  test('an unknown floor is not found', async ({ page }) => {
    await open(page, '/floors/nope');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Floor not found');
    await expect(page.getByTestId('pool-message')).toContainText('There is no floor called “nope”.');
  });

  test('a 503 says the pool is starting', async ({ page }) => {
    await page.route('**/api/floors/directional', (route) => route.fulfill({ status: 503, json: { detail: 'starting' } }));
    await open(page, '/floors/directional');
    await expect(page.getByTestId('pool-message')).toContainText('The strategy pool is starting');
    await expect(board(page)).toBeHidden();
  });
});
