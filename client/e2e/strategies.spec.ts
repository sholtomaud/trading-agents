import { test, expect, type Page } from '@playwright/test';
import { expectNoOverflow, open } from './page-helpers.ts';

// The strategy leaderboard (/strategies) and one strategy (/strategies/:id). On the golden
// fixtures the pools hold the three seed strategies: two Directional, one Market-neutral.

const mask = (page: Page) => [page.locator('price-ticker'), page.locator('world-clock')];
const table = (page: Page) => page.getByRole('table', { name: 'Strategies', exact: true });
const rows = (page: Page) => table(page).locator('tbody tr');

test.describe('leaderboard (golden fixtures)', () => {
  test.beforeEach(async ({ page }) => {
    await open(page, '/strategies');
    await expect(table(page)).toBeVisible();
  });

  test('every strategy across floors, ranked on forward results', async ({ page }) => {
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Strategies');
    await expect(page.getByTestId('count')).toHaveText('3 of 3 strategies');
    await expect(rows(page)).toHaveCount(3);
    await expect(page.locator('.sp-ranked')).toContainText('forward days before it ranks');
    await expect(table(page).getByRole('columnheader', { name: 'Backtest · never ranks' })).toBeVisible();
    await expect(page.getByRole('navigation').getByRole('link', { name: 'Strategies' })).toHaveAttribute('aria-current', 'page');
  });

  test('filter by floor and status, kept in the URL', async ({ page }) => {
    await page.getByRole('combobox', { name: 'Floor', exact: true }).selectOption('market_neutral');
    await expect(rows(page)).toHaveCount(1);
    await expect(page.getByTestId('count')).toHaveText('1 of 3 strategies');
    await expect(page).toHaveURL('/strategies?floor=market_neutral');
    await expect(rows(page).first()).toContainText('Market-neutral');

    await page.getByRole('combobox', { name: 'Floor', exact: true }).selectOption('');
    await page.getByRole('combobox', { name: 'Status', exact: true }).selectOption('retired');
    await expect(page.getByText('No strategies match these filters.')).toBeVisible();
    await expect(page).toHaveURL('/strategies?status=retired');
  });

  test('filters are read from the URL', async ({ page }) => {
    await page.goto('/strategies?floor=directional');
    await expect(rows(page)).toHaveCount(2);
    await expect(page.getByRole('combobox', { name: 'Floor', exact: true })).toHaveValue('directional');
  });

  test('a strategy link opens its page', async ({ page }) => {
    const link = rows(page).first().getByRole('link').first();
    const name = (await link.textContent())!;
    await link.click();
    await expect(page).toHaveURL(/\/strategies\/.+/);
    await expect(page.getByRole('heading', { level: 1 })).toContainText(name);
  });

  test('screenshot at 1280 × 800', async ({ page }) => {
    await expect(page).toHaveScreenshot('strategies.png', { fullPage: true, mask: mask(page) });
  });

  test('fits a 390 px phone without sideways scrolling', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
  });
});

test.describe('one strategy (golden fixtures)', () => {
  async function openSeed(page: Page, pattern: RegExp) {
    await open(page, '/strategies');
    await table(page).getByRole('link', { name: pattern }).first().click();
    await expect(page.getByTestId('status')).toBeVisible();
  }

  test('forward results, the chart, the frozen backtest and the definition', async ({ page }) => {
    await openSeed(page, /hourly/i);
    await expect(page.getByTestId('subtitle')).toContainText('Directional floor');
    for (const label of ['Rank', 'Forward return', 'Sharpe', 'Max drawdown', 'vs buy & hold', 'Forward days']) {
      await expect(page.getByRole('group', { name: label, exact: true })).toBeVisible();
    }
    await expect(page.getByRole('region', { name: 'Forward equity against buy-and-hold' })).toBeVisible();
    const backtest = page.getByRole('region', { name: /^Backtest/ });
    await expect(backtest).toContainText('frozen · never ranks');
    await expect(backtest).toContainText('Deflated Sharpe');
    await expect(backtest).toContainText('Variants tried');
    const def = page.getByRole('region', { name: 'Definition' });
    await expect(def.getByRole('link', { name: 'Directional' })).toHaveAttribute('href', '/floors/directional');
    await expect(page.getByRole('table', { name: 'Held by' })).toBeVisible();
  });

  test('a seed names velez-agent and links to its trial', async ({ page }) => {
    await openSeed(page, /hourly/i);
    const def = page.getByRole('region', { name: 'Definition' });
    await expect(def).toContainText('Seed (velez-agent candidate)');
    await expect(def.getByRole('link', { name: /\(seed\)/ })).toHaveAttribute('href', /^\/trials\//);
  });

  test('a strategy still warming up says so', async ({ page }) => {
    await openSeed(page, /carry/i);
    const status = await page.getByTestId('status').textContent();
    if (status === 'Warming up') {
      await expect(page.locator('.sg-banner')).toContainText(/Warming up: warming up \(\d+\/14 days\)/);
      await expect(page.getByRole('group', { name: 'Rank', exact: true })).toContainText('unranked');
    }
  });

  test('screenshot at 1280 × 800', async ({ page }) => {
    await openSeed(page, /hourly/i);
    await expect(page).toHaveScreenshot('strategy.png', { fullPage: true, mask: mask(page) });
  });
});

test.describe('without data', () => {
  test('an unknown strategy is not found', async ({ page }) => {
    await open(page, '/strategies/nope');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Strategy not found');
    await expect(page.getByTestId('pool-message')).toContainText('There is no strategy called “nope”.');
  });

  test('a 503 says the pool is starting', async ({ page }) => {
    await page.route('**/api/strategies', (route) => route.fulfill({ status: 503, json: { detail: 'starting' } }));
    await open(page, '/strategies');
    await expect(page.getByTestId('pool-message')).toContainText('The strategy pool is starting');
    await expect(table(page)).toBeHidden();
  });
});
