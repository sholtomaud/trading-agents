import { test, expect, type Page } from '@playwright/test';
import { EMPTY_URL } from './servers.ts';
import { expectNoOverflow, open } from './page-helpers.ts';

const kpi = (page: Page, label: string) => page.getByRole('group', { name: label });

test.describe('trials list (golden fixtures)', () => {
  test.beforeEach(async ({ page }) => {
    await open(page, '/trials');
  });

  test('a row per trial, linking to its page', async ({ page }) => {
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Seed trials');
    const table = page.getByRole('table', { name: 'Paper trials' });
    await expect(table.getByRole('row')).toHaveCount(4);
    const hourly = table.getByRole('row', { name: /velez-agent hourly 5x/ });
    await expect(hourly).toContainText('−$1,042');
    await expect(hourly).toContainText('−10.42%');
    await expect(hourly).toContainText('+14.40%');
    await expect(hourly).toContainText('12.57%');
    await expect(hourly).toContainText('13 of 90');
    await hourly.getByRole('link', { name: 'velez-agent hourly 5x' }).click();
    await expect(page).toHaveURL('/trials/hourly_5x');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('velez-agent hourly 5x');
  });

  test('accessibility tree', async ({ page }) => {
    await expect(page.getByRole('table', { name: 'Paper trials' })).toMatchAriaSnapshot(`
      - table "Paper trials":
        - rowgroup:
          - row "Trial Engine Status Days P&L Return vs BTC Max drawdown":
            - columnheader "Trial"
            - columnheader "Engine"
            - columnheader "Status"
            - columnheader "Days"
            - columnheader "P&L"
            - columnheader "Return"
            - columnheader "vs BTC"
            - columnheader "Max drawdown"
        - rowgroup:
          - row /funding carry BTC\\+ETH/:
            - cell /funding carry BTC\\+ETH/:
              - link "funding carry BTC+ETH"
            - cell "Carry · market-neutral"
            - cell "running estimated funding"
            - cell "9 of 90"
            - cell "−$25"
            - cell "−0.25%"
            - cell "+4.32%"
            - cell "0.27%"
          - row /velez-agent hourly 5x/:
            - cell /velez-agent hourly 5x/:
              - link "velez-agent hourly 5x"
            - cell "Velez agent"
            - cell "running"
            - cell "13 of 90"
            - cell "−$1,042"
            - cell "−10.42%"
            - cell "+14.40%"
            - cell "12.57%"
          - row /trend 1d/:
            - cell /trend 1d/:
              - link "trend 1d (BTC or cash)"
            - cell "Trend"
            - cell "running"
            - cell "13 of 90"
            - cell "$0"
            - cell "+0.00%"
            - cell "+24.82%"
            - cell "0.00%"
    `);
  });

  test('screenshot at 1280 and at 390 without sideways scrolling', async ({ page }) => {
    await expect(page).toHaveScreenshot('trials-list.png', { fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('trials-list-390.png', { fullPage: true });
  });
});

test.describe('trial page (golden fixtures)', () => {
  test('KPIs, equity against BTC, closed trades and candidate details', async ({ page }) => {
    await open(page, '/trials/hourly_5x');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('velez-agent hourly 5x');
    await expect(page).toHaveTitle('velez-agent hourly 5x · Trading Agents');
    await expect(kpi(page, 'P&L')).toContainText('−$1,042');
    await expect(kpi(page, 'P&L')).toContainText('−10.42% on $10,000');
    await expect(kpi(page, 'vs BTC')).toContainText('+14.40%');
    await expect(kpi(page, 'vs BTC')).toContainText('BTC buy-and-hold −24.82%');
    await expect(kpi(page, 'Max drawdown')).toContainText('12.57%');
    await expect(kpi(page, 'Fees paid')).toContainText('$126.74');
    await expect(kpi(page, 'Fees paid')).toContainText('1.27% of start capital');
    await expect(kpi(page, 'Trades')).toContainText('4');
    await expect(kpi(page, 'Days elapsed')).toContainText('13 of 90');

    const chart = page.getByRole('img', { name: /^Equity against BTC buy-and-hold/ });
    await expect(chart).toBeVisible();
    await expect(chart.locator('path.line.equity')).toHaveCount(1);
    await expect(chart.locator('path.line.benchmark')).toHaveCount(1);
    await expect(chart.locator('text.y-tick').first()).toHaveText(/^\$/);
    await expect(chart.locator('text.x-tick').first()).toHaveText('Dec 2');

    const trades = page.getByRole('table', { name: 'Trades' });
    await expect(trades.getByRole('row')).toHaveCount(5);
    await expect(trades.getByRole('row').nth(1)).toContainText('Dec 13 07:00');
    await expect(trades.getByRole('row').nth(1)).toContainText('−$344.58');
    await expect(trades.getByRole('row').nth(4)).toContainText('+$35.45');

    const details = page.getByRole('region', { name: 'Candidate' });
    await expect(details).toContainText('Velez agent (velez_gate)');
    await expect(details).toContainText('Frozen on2026-12-02');
    await expect(details).toContainText('Best test result of the open search');
    await expect(details.getByRole('group', { name: 'Config values' })).toContainText('lev5');
    await expect(details.getByRole('group', { name: 'Config values' })).toContainText('splits.train2020-01-31 → 2024-02-07');
    await expect(page.getByRole('note')).toHaveCount(0);
    await expect(page).toHaveScreenshot('trial-hourly.png', { fullPage: true });
  });

  test('carry: open legs, estimated funding and the caveat banner', async ({ page }) => {
    await open(page, '/trials/carry_btc_eth');
    await expect(page.getByRole('note', { name: 'Caveat' })).toContainText('Market-neutral carry, not a directional edge.');
    await expect(page.getByTestId('estimated')).toHaveText('estimated funding');
    const trades = page.getByRole('table', { name: 'Trades' });
    await expect(trades.getByRole('row')).toHaveCount(3);
    await expect(trades.getByRole('row').nth(1)).toContainText('open');
    await expect(trades.getByRole('row').nth(1)).toContainText('long spot / short perp');
    await expect(page.getByRole('region', { name: 'Candidate' }).getByRole('group', { name: 'Config values' })).toContainText(
      'coinsBTC, ETH'
    );
    await expect(page.locator('trial-page')).toMatchAriaSnapshot(`
      - heading "funding carry BTC+ETH" [level=1]
      - note "Caveat": /Market-neutral carry, not a directional edge\\./
      - region "Summary":
        - group "P&L":
          - text: P&L −$25 −0.25% on $10,000
        - group "vs BTC":
          - text: vs BTC +4.32% BTC buy-and-hold −4.57%
        - group "Max drawdown":
          - text: /Max drawdown 0\\.27% now \\d+\\.\\d\\d% below peak/
        - group "Fees paid":
          - text: Fees paid $38.00 0.38% of start capital
        - group "Trades":
          - text: Trades 2 2 open
        - group "Days elapsed":
          - text: Days elapsed 9 of 90 marked to 2026-12-15
    `);
    await expect(page).toHaveScreenshot('trial-carry.png', { fullPage: true });
  });

  test('fits a 390 px phone', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, '/trials/hourly_5x');
    await expect(page.getByRole('table', { name: 'Trades' }).getByRole('row')).toHaveCount(5);
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('trial-hourly-390.png', { fullPage: true });
  });

  test('an unknown trial says so', async ({ page }) => {
    await open(page, '/trials/nope');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Trial not found');
    await expect(page.getByText('There is no trial called “nope”.')).toBeVisible();
    await expect(page.getByRole('link', { name: 'All trials' })).toHaveAttribute('href', '/trials');
  });
});

test.describe('trial page waiting for the first day (no run files)', () => {
  test.use({ baseURL: EMPTY_URL });

  test('no chart, no trades, dashes instead of zeros', async ({ page }) => {
    await open(page, '/trials/trend_1d');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('trend 1d (BTC or cash)');
    await expect(page.getByText('Waiting for the first full day')).toBeVisible();
    await expect(page.getByRole('img', { name: /^Equity/ })).toHaveCount(0);
    await expect(kpi(page, 'P&L')).toContainText('no completed day yet');
    await expect(kpi(page, 'Days elapsed')).toContainText('0 of 90');
    await expect(page.getByRole('region', { name: 'Trades' })).toContainText('No trades yet');
    await expect(page.getByRole('region', { name: 'Candidate' })).toContainText('Frozen on2026-12-02');
    await expect(page).toHaveScreenshot('trial-waiting.png', { fullPage: true });
  });
});
