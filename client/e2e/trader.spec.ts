import { test, expect, type Page } from '@playwright/test';
import { expectNoOverflow, open } from './page-helpers.ts';

// A trader's page, /traders/:id, reached from its floor page (trader ids come from the server).

const mask = (page: Page) => [page.locator('price-ticker'), page.locator('world-clock')];

async function openFirstTrader(page: Page) {
  await open(page, '/floors/directional');
  const link = page.getByRole('table', { name: 'Traders' }).getByRole('link').first();
  await link.click();
  await expect(page).toHaveURL(/\/traders\/.+/);
  await expect(page.getByTestId('style')).toBeVisible();
}

test.describe('loaded (golden fixtures)', () => {
  test('style, capital, equity, holdings and rebalances', async ({ page }) => {
    await openFirstTrader(page);
    await expect(page.getByTestId('style')).toContainText(/^Style: (Top 1|Top 3|Inverse volatility|Momentum|Diversifier)\./);
    await expect(page.getByTestId('subtitle').getByRole('link', { name: 'Directional floor' })).toHaveAttribute(
      'href',
      '/floors/directional'
    );
    for (const label of ['Capital', 'Share of floor', 'Equity now', 'Forward return', 'Sharpe', 'Max drawdown']) {
      await expect(page.getByRole('group', { name: label, exact: true })).toBeVisible();
    }
    await expect(page.getByRole('region', { name: 'Trader equity' })).toBeVisible();
    await expect(page.getByRole('table', { name: 'Current holdings' })).toBeVisible();
    await expect(page.getByRole('table', { name: 'Rebalance history' })).toBeVisible();
  });

  test('a holding links to its strategy', async ({ page }) => {
    await openFirstTrader(page);
    const links = page.getByRole('table', { name: 'Current holdings' }).getByRole('link');
    if ((await links.count()) > 0) {
      await expect(links.first()).toHaveAttribute('href', /^\/strategies\//);
    } else {
      await expect(page.getByRole('table', { name: 'Current holdings' })).toContainText('In cash');
    }
  });

  test('screenshot at 1280 × 800', async ({ page }) => {
    await openFirstTrader(page);
    await expect(page).toHaveScreenshot('trader.png', { fullPage: true, mask: mask(page) });
  });

  test('fits a 390 px phone without sideways scrolling', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await openFirstTrader(page);
    await expectNoOverflow(page);
  });
});

test.describe('without data', () => {
  test('an unknown trader is not found', async ({ page }) => {
    await open(page, '/traders/nope');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Trader not found');
    await expect(page.getByTestId('pool-message')).toContainText('There is no trader called “nope”.');
  });

  test('a 503 says the pool is starting', async ({ page }) => {
    await page.route('**/api/traders/t1', (route) => route.fulfill({ status: 503, json: { detail: 'starting' } }));
    await open(page, '/traders/t1');
    await expect(page.getByTestId('pool-message')).toContainText('The strategy pool is starting');
  });
});
