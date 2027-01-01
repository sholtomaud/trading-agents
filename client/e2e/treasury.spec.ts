import { test, expect, type Page } from '@playwright/test';
import type { Treasury } from '../../contract/types.ts';
import { expectNoOverflow, open } from './page-helpers.ts';

// The treasury ('/ceo/treasury'). Loaded tests compare the page with the golden server's
// /api/treasury; the coverage tests use a fixed treasury.

const mask = (page: Page) => [page.locator('price-ticker'), page.locator('world-clock')];

const TREASURY: Treasury = {
  as_of: '2026-12-16T00:00:00Z',
  nav: 29500,
  liquid: 13000,
  reserve_required: 12000,
  reserve_months: 6,
  costs: [
    { kind: 'hosting', label: 'VM', monthly: 80, last_30d: 80, source: 'config' },
    { kind: 'salary', label: 'CEO salary', monthly: 1800, last_30d: 1800, source: 'config' },
    { kind: 'exchange_fees', label: 'Exchange fees', monthly: 12, last_30d: 10, source: 'trades' },
    { kind: 'tokens', label: 'LLM tokens', monthly: 108, last_30d: 95, source: 'metered' },
  ],
  costs_monthly: 2000,
  income_30d: 140,
  costs_30d: 1985,
  net_cash_flow_30d: -1845,
  cost_ratio: 0.8136,
  breakeven_return_pct: 81.36,
  cash_flow: [
    { date: '2026-12-13', income: 30, costs: 66, net: -36 },
    { date: '2026-12-14', income: -10, costs: 66, net: -76 },
    { date: '2026-12-15', income: 55, costs: 67, net: -12 },
  ],
  paper_note: 'Income is paper until there is real capital.',
};

test.describe('loaded (golden fixtures)', () => {
  test.beforeEach(async ({ page }) => {
    await open(page, '/ceo/treasury');
    await expect(page.getByTestId('cash-tiles')).toBeVisible();
  });

  test('heading, the CEO tab, and paper against real', async ({ page }) => {
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Treasury');
    await expect(page.getByRole('navigation').getByRole('link', { name: 'Details' })).toHaveAttribute('aria-current', 'page');
    await expect(page.getByText('Costs are real; trading income is paper.')).toBeVisible();
  });

  test('income, costs, net, cost ratio and break-even; NAV, liquid and reserve', async ({ page }) => {
    for (const [label, basis] of [
      ['Trading income', 'paper'],
      ['Costs', 'real'],
      ['Net cash flow', 'paper'],
      ['Cost ratio', 'paper'],
      ['Break-even return', 'paper'],
      ['NAV', 'paper'],
      ['Liquid', 'paper'],
      ['Reserve required', 'real'],
    ]) {
      const tile = page.getByRole('group', { name: label, exact: true });
      await expect(tile).toBeVisible();
      await expect(tile.locator(`.badge.${basis}`)).toHaveText(basis);
    }
    await expect(page.getByRole('meter', { name: 'Reserve coverage' })).toBeVisible();
  });

  test('a row per cost line, or unknown when there are none', async ({ page, request }) => {
    const t = (await (await request.get('/api/treasury')).json()) as Treasury;
    const table = page.getByRole('table', { name: 'Cost lines' });
    if (t.costs.length) {
      await expect(table.getByRole('columnheader')).toHaveText(['Kind', 'Cost', 'Monthly', 'Last 30 days', 'Source']);
      await expect(table.locator('tbody tr')).toHaveCount(t.costs.length);
    } else {
      await expect(table).toContainText('costs are unknown, not zero');
    }
    const chart = page.getByRole('img', { name: /Daily cash flow/ });
    if (t.cash_flow.length >= 2) await expect(chart).toBeVisible();
    else await expect(page.getByText('No day of cash flow recorded yet.')).toBeVisible();
  });

  test('screenshot at 1280 × 800', async ({ page }) => {
    await expect(page).toHaveScreenshot('treasury.png', { fullPage: true, mask: mask(page) });
  });

  test('fits a 390 px phone without sideways scrolling', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('treasury-390.png', { fullPage: true, mask: mask(page) });
  });
});

test.describe('a fixed treasury', () => {
  test.beforeEach(async ({ page }) => {
    await page.route('**/api/treasury', (route) => route.fulfill({ json: TREASURY }));
    await open(page, '/ceo/treasury');
    await expect(page.getByTestId('cash-tiles')).toBeVisible();
  });

  test('the figures as the page shows them', async ({ page }) => {
    await expect(page.getByRole('group', { name: 'Net cash flow' })).toContainText('−$1,845');
    await expect(page.getByRole('group', { name: 'Cost ratio' })).toContainText('81.36% of NAV a year');
    await expect(page.getByRole('group', { name: 'Break-even return' })).toContainText('+81.36% a year');
    await expect(page.getByRole('group', { name: 'Reserve required' })).toContainText('6 months of operating costs');
    await expect(page.getByText('Income is paper until there is real capital.')).toBeVisible();
  });

  test('reserve coverage: a thin margin, with its bar', async ({ page }) => {
    const meter = page.getByRole('meter', { name: 'Reserve coverage' });
    await expect(meter).toHaveAttribute('aria-valuetext', '1.08× the reserve');
    await expect(page.getByTestId('coverage')).toContainText('Thin margin');
    await expect(page.getByTestId('coverage')).toContainText('$13,000 liquid (paper) against $12,000 required (real costs).');
  });

  test('cost lines largest first with a total; the cash-flow chart has three lines', async ({ page }) => {
    const rows = page.getByRole('table', { name: 'Cost lines' }).getByRole('row');
    await expect(rows).toHaveCount(6);
    await expect(rows.nth(1)).toContainText('SalaryCEO salary$1,800$1,800configured');
    await expect(rows.nth(5)).toContainText('Total$2,000$1,985');
    await expect(page.locator('.tr-chart path.line')).toHaveCount(3);
  });

  test('screenshot of a fixed treasury at 1280 × 800', async ({ page }) => {
    await expect(page).toHaveScreenshot('treasury-fixed.png', { fullPage: true, mask: mask(page) });
  });
});

test('a 503 says the treasury is not running yet', async ({ page }) => {
  await page.route('**/api/treasury', (route) => route.fulfill({ status: 503, json: { detail: 'the treasury is not running' } }));
  await open(page, '/ceo/treasury');
  await expect(page.getByTestId('pool-message').locator('strong')).toHaveText('The treasury is not running yet');
  await expect(page.getByTestId('cash-tiles')).toBeHidden();
});
