import { test, expect, type Page, type WebSocketRoute } from '@playwright/test';
import type { FloorDetail, Fund, LiveMessage, Treasury } from '../../contract/types.ts';
import { NOW, expectNoOverflow, freeze, open } from './page-helpers.ts';
import { SIMS_URL } from './servers.ts';

// The front page: how the fund is going on one screen. What it is worth and the sums behind it, what it spends, and
// each floor with its agents. Compared with what the server returns; the live message is made up, and no result.

const hero = (page: Page) => page.getByRole('region', { name: 'How the fund is going' });
const table = (page: Page) => page.getByRole('table', { name: 'Floors and agents' });
const spending = (page: Page) => page.getByRole('region', { name: 'Spending' });
const dollars = (v: number) => `$${Math.round(Math.abs(v)).toLocaleString('en-US')}`;

for (const path of ['/', '/ceo']) {
  test(`${path} is the Fund page, with a short menu and no price tape`, async ({ page }) => {
    await open(page, path);
    await expect(page.getByRole('heading', { level: 1 })).toContainText('Fund');
    const menu = page.getByRole('navigation', { name: 'Main' });
    await expect(menu.getByRole('link')).toHaveText(['Fund', 'Training', 'Markets', 'Details', 'Settings']);
    await expect(menu.getByRole('link', { name: 'Fund' })).toHaveAttribute('aria-current', 'page');
    await expect(page.getByRole('navigation', { name: 'Details' })).toBeHidden();
    await expect(page.locator('price-ticker')).toBeHidden();
    await expect(page.locator('world-clock')).toBeHidden();
  });
}

test('the worth, the result and the sums behind it', async ({ page, request }) => {
  const fund = (await (await request.get('/api/fund')).json()) as Fund;
  const treasury = (await (await request.get('/api/treasury')).json()) as Treasury;
  await open(page, '/');
  await expect(hero(page).getByTestId('worth')).toHaveText(dollars(treasury.nav));
  await expect(hero(page).getByTestId('worth-at')).toHaveText('at the close of Dec 15, 2026');
  await expect(hero(page).getByTestId('result')).toContainText('since it started on Dec 2, 2026');
  await expect(hero(page).getByTestId('early')).toContainText('Day 13');
  await expect(hero(page).getByTestId('sums').getByRole('term')).toHaveText(['Started with', 'Made by trading', 'Spent', 'Worth now']);
  await expect(hero(page).getByTestId('sums')).toContainText(dollars(fund.capital));
  await expect(hero(page).getByTestId('checks').getByRole('term')).toHaveText(['Trading', 'Needs you']);
  await expect(hero(page).locator('line-chart svg')).toBeVisible();
});

test('every floor, and every agent on it, with a link to each', async ({ page, request }) => {
  const fund = (await (await request.get('/api/fund')).json()) as Fund;
  await open(page, '/');
  for (const f of fund.floors) {
    const d = (await (await request.get(`/api/floors/${f.id}`)).json()) as FloorDetail;
    const body = table(page).locator(`tbody[data-floor="${f.id}"]`);
    await expect(body.getByRole('link', { name: f.name, exact: true })).toHaveAttribute('href', `/floors/${f.id}`);
    await expect(body.locator('tr.agent')).toHaveCount(d.traders_list.length);
    for (const t of d.traders_list) {
      const row = body.locator(`tr[data-agent="${t.id}"]`);
      await expect(row.getByRole('link')).toHaveAttribute('href', `/traders/${t.id}`);
      await expect(row).toContainText(dollars(t.equity_now));
    }
  }
  await table(page).getByRole('link', { name: 'Momentum' }).first().click();
  await expect(page).toHaveURL(/\/traders\//);
});

test('with no costs entered, spending says so and links to the form', async ({ page }) => {
  await open(page, '/');
  await expect(spending(page)).toContainText('No costs are entered');
  await spending(page).getByRole('link', { name: 'Enter your costs and salary →' }).click();
  await expect(page).toHaveURL('/ceo/settings?form=costs');
});

test('new starting amounts are one click away', async ({ page }) => {
  await open(page, '/');
  await hero(page).getByRole('link', { name: 'Start again with new amounts →' }).click();
  await expect(page).toHaveURL('/ceo/settings?form=start');
  await expect(page.locator('fund-restart').getByLabel('Directional floor (USD)')).toBeVisible();
  await expect(page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Settings' })).toHaveAttribute('aria-current', 'page');
});

test('live prices move the worth and the floors, not the agents', async ({ page }) => {
  await freeze(page);
  const sockets: WebSocketRoute[] = [];
  await page.routeWebSocket(/\/ws\/live$/, (ws) => void sockets.push(ws));
  await page.goto('/');
  await expect(table(page)).toBeVisible();
  await expect(table(page).getByRole('columnheader', { name: 'Since the close, live' })).toHaveCount(0);
  const message = (pnl: number): LiveMessage => ({
    v: 0, ts: NOW.toISOString(), feed: 'ok', feed_kind: 'binance', simulated: false, live: true, prices: [],
    fund: { mark_date: '2026-12-15', mark_equity: 20000, pnl, equity: 20000 + pnl, open: 1, flat: 0, unknown: 0, strategies: [],
      floors: [
        { id: 'directional', name: 'Directional', mark_equity: 10000, pnl, equity: 10000 + pnl },
        { id: 'market_neutral', name: 'Market-neutral', mark_equity: 10000, pnl: 0, equity: 10000 },
      ] },
  });
  sockets.at(-1)!.send(JSON.stringify(message(40)));
  await expect(hero(page).getByTestId('worth')).toHaveText('$20,040');
  await expect(hero(page).getByTestId('worth-at')).toHaveText('at live prices');
  await expect(table(page).getByRole('columnheader', { name: 'Since the close, live' })).toBeVisible();
  await expect(table(page).locator('tbody[data-floor="directional"] tr.floor')).toContainText('+$40.00');
  sockets.at(-1)!.send(JSON.stringify(message(-60)));
  await expect(hero(page).getByTestId('result')).toContainText('Down $60');
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoOverflow(page);
});

test('a fund that is not ready says so', async ({ page }) => {
  await page.route('**/api/fund', (route) => route.fulfill({ status: 503, json: { detail: 'starting' } }));
  await open(page, '/');
  await expect(page.getByTestId('pool-message')).toContainText('starting');
  await expect(hero(page)).toBeHidden();
});

test.describe('with costs entered', () => {
  test.use({ baseURL: SIMS_URL });

  test('what it spends, line by line, and what that took from the fund', async ({ page, request }) => {
    const treasury = (await (await request.get('/api/treasury')).json()) as Treasury;
    await open(page, '/');
    const costs = spending(page).getByRole('table', { name: 'Spending' });
    await expect(costs.getByRole('row', { name: /^CEO salary/ })).toContainText('$5,000');
    await expect(costs.getByRole('row', { name: /^Total/ })).toContainText(dollars(treasury.costs_monthly));
    await expect(hero(page).getByTestId('worth')).toHaveText(dollars(treasury.nav));
    await expect(hero(page).getByTestId('result')).toContainText('Down');
    await expect(hero(page).getByTestId('sums')).toContainText(`−${dollars(20000 - treasury.nav)}`);
  });

  test('screenshots: a laptop and a phone', async ({ page }) => {
    await open(page, '/');
    await expect(table(page)).toBeVisible();
    await expect(hero(page).locator('line-chart svg')).toBeVisible();
    await expect(page).toHaveScreenshot('fund-page.png', { fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('fund-page-390.png', { fullPage: true });
  });
});
