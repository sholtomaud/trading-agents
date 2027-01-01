import { test, expect, type Page } from '@playwright/test';
import { NOW, expectNoOverflow, freeze, open, relay } from './page-helpers.ts';

// The header's price tape and world clock, on the market and detail pages (fund-page.spec.ts checks they stay off the Fund page). The clock is frozen at NOW
// (Wed 2026-12-16 09:30 UTC) and the browser runs in UTC (playwright.config.ts), so local time is
// UTC. GET /api/ticker is answered here, so the tape does not depend on the server's feed.

type Item = { symbol: string; price: number | null; open_24h: number | null; t: string | null };

async function ticker(page: Page, feed: 'ok' | 'lagging' | 'down', items: Item[]) {
  await page.route('**/api/ticker', (route) => route.fulfill({ json: { feed, items } }));
}

const tape = (page: Page) => page.getByTestId('price-tape');
const health = (page: Page) => page.getByTestId('price-health');
const clock = (page: Page) => page.getByRole('list', { name: 'World clock' });

const STATUS = {
  version: '0',
  mode: 'paper',
  started_at: NOW.toISOString(),
  data_as_of: '2026-12-15',
  next_refresh_at: null,
};

test.describe('world clock', () => {
  test('local time, UTC and each exchange, open or closed', async ({ page }) => {
    await ticker(page, 'ok', []);
    await open(page, '/details');
    await expect(clock(page)).toMatchAriaSnapshot(`
      - list "World clock":
        - listitem: Local 09:30:00
        - listitem: UTC 09:30:00
        - listitem: NYSE 04:30 closed
        - listitem: LSE 09:30 open
        - listitem: XETRA 10:30 open
        - listitem: TSE 18:30 closed
        - listitem: HKEX 17:30 closed
        - listitem: ASX 20:30 closed
        - listitem: Crypto 24/7
    `);
  });

  test('ticks every second', async ({ page }) => {
    await ticker(page, 'ok', []);
    await open(page, '/details');
    await page.clock.runFor(2000);
    await expect(clock(page).getByRole('listitem').first()).toHaveText('Local 09:30:02');
  });

  test('says the hours are regular hours without holidays', async ({ page }) => {
    await ticker(page, 'ok', []);
    await open(page, '/details');
    await expect(clock(page)).toHaveAttribute('title', /holidays not included/);
    await expect(clock(page).getByRole('listitem').filter({ hasText: 'NYSE' })).toHaveAttribute(
      'title',
      'New York (NYSE) 04:30, closed (opens 09:30 local). Regular hours, holidays not included.'
    );
  });

  test('is on the detail pages, and where nothing is found', async ({ page }) => {
    await ticker(page, 'ok', []);
    for (const path of ['/strategies', '/trials', '/floor', '/nowhere']) {
      await open(page, path);
      await expect(clock(page)).toBeVisible();
    }
  });
});

test.describe('price tape', () => {
  test('filled from GET /api/ticker with the 24 h change', async ({ page }) => {
    await ticker(page, 'ok', [
      { symbol: 'BTCUSDT', price: 50000, open_24h: 48000, t: NOW.toISOString() },
      { symbol: 'ETHUSDT', price: 1400, open_24h: 1500, t: NOW.toISOString() },
      { symbol: 'SOLUSDT', price: 100, open_24h: null, t: NOW.toISOString() },
    ]);
    await open(page, '/details');
    const first = tape(page).locator('ul:not([aria-hidden])');
    await expect(first.getByRole('listitem')).toHaveText(['BTC $50,000.00 +4.17%', 'ETH $1,400.00 −6.67%', 'SOL $100.00']);
    await expect(first.locator('[data-sym="BTCUSDT"] .chg')).toHaveClass(/up/);
    await expect(first.locator('[data-sym="ETHUSDT"] .chg')).toHaveClass(/down/);
    await expect(health(page)).toBeHidden();
  });

  test('stream prices update it and flash briefly', async ({ page }) => {
    await ticker(page, 'ok', [{ symbol: 'BTCUSDT', price: 50000, open_24h: 48000, t: '2026-12-16T09:00:00Z' }]);
    await freeze(page);
    const ws = await relay(page);
    await page.goto('/details');
    await expect(page.getByTestId('connection')).toHaveText('Live');
    const btc = tape(page).locator('ul:not([aria-hidden]) [data-sym="BTCUSDT"]');
    await expect(btc).toHaveText('BTC $50,000.00 +4.17%');
    ws.send('price', { symbol: 'BTCUSDT', t: NOW.toISOString(), close: 51000 });
    await expect(btc).toHaveText('BTC $51,000.00 +6.25%');
    await expect(btc).toHaveClass(/flash-up/);
    await page.clock.runFor(1500);
    await expect(btc).not.toHaveClass(/flash-up/);
  });

  test('no prices says so rather than showing any', async ({ page }) => {
    await ticker(page, 'ok', []);
    await open(page, '/details');
    await expect(health(page)).toHaveText('No prices from the feed yet');
    await expect(tape(page)).toBeHidden();
  });

  test('a feed that goes down marks the prices stale', async ({ page }) => {
    await ticker(page, 'ok', [{ symbol: 'BTCUSDT', price: 50000, open_24h: null, t: NOW.toISOString() }]);
    await freeze(page);
    const ws = await relay(page);
    await page.goto('/details');
    await expect(page.getByTestId('connection')).toHaveText('Live');
    ws.send('status', { ...STATUS, feed: 'down' });
    await expect(health(page)).toHaveText('Prices stale · feed down');
    await expect(tape(page)).toHaveClass(/stale/);
    ws.send('status', { ...STATUS, feed: 'lagging' });
    await expect(health(page)).toHaveText('Prices stale · feed lagging');
    ws.send('status', { ...STATUS, feed: 'ok' });
    await expect(health(page)).toBeHidden();
  });

  test('an offline server marks them stale', async ({ page }) => {
    await ticker(page, 'ok', []);
    await freeze(page);
    await page.routeWebSocket(/\/ws$/, (ws) => ws.close());
    await page.goto('/details');
    await expect(page.getByTestId('connection')).toContainText('Offline');
    await expect(health(page)).toHaveText('Prices stale · server offline');
  });

  test('does not scroll under reduced motion, scrolls and pauses on hover otherwise', async ({ page }) => {
    await ticker(page, 'ok', [{ symbol: 'BTCUSDT', price: 50000, open_24h: null, t: NOW.toISOString() }]);
    await open(page, '/details');
    const track = tape(page).locator('.track');
    await expect(track).toHaveCSS('animation-name', 'none');
    await expect(tape(page).locator('ul[aria-hidden="true"]')).toBeHidden();

    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await expect(track).toHaveCSS('animation-name', 'price-ticker-scroll');
    await expect(track).toHaveCSS('animation-play-state', 'running');
    await tape(page).hover();
    await expect(track).toHaveCSS('animation-play-state', 'paused');
  });

  test('the old BTC/ETH prices beside the connection badge are unchanged', async ({ page }) => {
    await ticker(page, 'ok', []);
    await open(page, '/details');
    await expect(page.getByTestId('ticker')).toHaveText('BTC — ETH —');
  });
});

test.describe('layout', () => {
  test.beforeEach(async ({ page }) => {
    await ticker(page, 'ok', [
      { symbol: 'BTCUSDT', price: 50000, open_24h: 48000, t: NOW.toISOString() },
      { symbol: 'ETHUSDT', price: 1400, open_24h: 1500, t: NOW.toISOString() },
    ]);
  });

  test('header screenshot at 1280 px', async ({ page }) => {
    await open(page, '/strategies');
    await expect(page.locator('app-header')).toHaveScreenshot('header.png');
  });

  test('fits a 390 px phone without sideways scrolling', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, '/strategies');
    await expectNoOverflow(page);
    await expect(page.locator('app-header')).toHaveScreenshot('header-390.png');
  });
});
