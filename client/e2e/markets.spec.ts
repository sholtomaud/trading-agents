import { test, expect, type Page, type WebSocketRoute } from '@playwright/test';
import type { FundRow, MarketsMessage, Mover, SectorRow } from '../../contract/types.ts';
import { NOW, expectNoOverflow, freeze, open } from './page-helpers.ts';

// The market panels in the CEO page's margins, on /markets and in windows of their own (/ws/markets).

const mover = (symbol: string, name: string, sector: string | null, change_24h: number, price: number): Mover => ({
  symbol, name, sector, kind: sector ? 'stock' : 'crypto', price, change_24h, volume: 5e6, live: true,
});
const sector = (name: string, change_24h: number, up: number, count: number, best: string): SectorRow => ({
  name, change_24h, change_30d: change_24h * 3, up, count, best, worst: 'X',
});
const fund = (group: string, symbol: string, name: string, month: number | null): FundRow => ({
  group, symbol, name, price: 100, live: true, paper: symbol === 'FUND', as_of: symbol === 'FUND' ? '2026-12-15' : null,
  change_24h: 0.004, change_7d: 0.01, change_30d: month, change_1y: null, vs_sp500_30d: month === null ? null : month - 0.03,
});

const message = (top = 0.0713, over: Partial<MarketsMessage> = {}): MarketsMessage => ({
  v: 0, ts: NOW.toISOString(), enabled: true,
  sources: [
    { name: 'Binance', state: 'ok', at: NOW.toISOString(), delay: 'live' },
    { name: 'CoinGecko', state: 'ok', at: NOW.toISOString(), delay: 'a minute or two behind' },
  ],
  movers: {
    stocks: {
      gainers: [mover('JPM', 'JPMorgan', 'Financials', top, 301.2), mover('JD', 'JD.com', 'Consumer discretionary', 0.0351, 28.4), mover('KO', 'Coca-Cola', 'Consumer staples', 0.0055, 71.3)],
      losers: [mover('NVDA', 'NVIDIA', 'Technology', -0.0496, 133.25), mover('MU', 'Micron', 'Technology', -0.0266, 764.7)],
    },
    crypto: { gainers: [mover('ZEC', 'Zcash', null, 0.0942, 402.1)], losers: [mover('UNI', 'Uniswap', null, -0.0312, 5.61)] },
  },
  sectors: {
    stocks: [sector('Financials', 0.0062, 5, 10, 'JPM'), sector('Health care', -0.004, 3, 5, 'MRNA'), sector('Technology', -0.0439, 2, 38, 'MSTR')],
    crypto: [{ name: 'Privacy', change_24h: 0.0881, change_30d: null, up: null, count: null, best: null, worst: null }],
  },
  regions: [
    { name: 'South Korea', fund: 'EWY', change_24h: 0.0542, change_30d: 0.1018 },
    { name: 'United States', fund: 'SPY', change_24h: -0.0071, change_30d: 0.0305 },
  ],
  funds: [fund('Our fund', 'FUND', 'Our fund', null), fund('Index funds', 'SPY', 'S&P 500', 0.03), fund('Blue chips', 'KO', 'Coca-Cola', 0.05)],
  pulse: [
    { key: 'stocks_up', name: 'Shares rising', change_24h: -0.0212, up: 26, count: 83 },
    { key: 'BTC', name: 'Bitcoin', change_24h: 0.0267, up: null, count: null },
  ],
  ...over,
});

/** Answers /ws/markets from the test, for every window. */
async function marketSocket(page: Page) {
  const sockets: WebSocketRoute[] = [];
  await page.context().routeWebSocket(/\/ws\/markets$/, (ws) => {
    sockets.push(ws);
    ws.send(JSON.stringify(message()));
  });
  return { send: (m: MarketsMessage) => sockets.forEach((s) => s.send(JSON.stringify(m))), drop: () => sockets.at(-1)!.close() };
}
const panel = (page: Page, name: string) => page.getByRole('region', { name });

test.describe('in the CEO page', () => {
  test('a server without a live feed shows no panels', async ({ page }) => {
    const answered = page.waitForEvent('websocket', (ws) => ws.url().endsWith('/ws/markets')).then((ws) => ws.waitForEvent('framereceived'));
    await open(page, '/details');
    await answered;
    await expect(page.locator('market-rail aside')).toBeHidden();
    await expect(page.locator('html')).not.toHaveClass(/has-market-rail/);
  });

  test('the margins fill with live boards', async ({ page }) => {
    const live = await marketSocket(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await open(page, '/details');
    const gainers = panel(page, 'Top gainers');
    await expect(gainers.getByRole('row').nth(1)).toContainText('ZEC');
    await expect(gainers.getByRole('row').nth(2)).toContainText('+7.13%');
    await expect(gainers.getByTestId('freshness')).toHaveText('Live');
    await expect(panel(page, 'Top losers')).toContainText('NVDA');
    await expect(panel(page, 'Sectors')).toContainText('2 of 38 rising');
    await expect(panel(page, 'Blue chips and ETFs')).toContainText('paper, to 2026-12-15');
    live.send(message(0.12));
    await expect(gainers.getByRole('row').nth(1)).toContainText('+12.00%');
    await gainers.getByRole('button', { name: 'Crypto' }).click();
    await expect(gainers.getByRole('row')).toHaveCount(2);
    await expectNoOverflow(page);
  });

  test('beside the page on a laptop, on both sides of a monitor, under it on a phone', async ({ page }) => {
    await marketSocket(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await open(page, '/details');
    await expect(panel(page, 'Top gainers')).toBeVisible();
    const box = async (sel: string) => (await page.locator(sel).first().boundingBox())!;
    const page1 = await box('ceo-page .page-head');
    expect((await box('market-panel[panel=pulse]')).x).toBeGreaterThan(page1.x + page1.width);
    await page.setViewportSize({ width: 2200, height: 1200 });
    const page2 = await box('ceo-page .page-head');
    const left = await box('market-panel[panel=pulse]');
    expect(left.x + left.width).toBeLessThan(page2.x);
    expect((await box('market-panel[panel=sectors]')).x).toBeGreaterThan(page2.x + page2.width);
    await expectNoOverflow(page);
    await page.setViewportSize({ width: 390, height: 844 });
    const directives = await box('.ceo-directives');
    expect((await box('market-panel[panel=pulse]')).y).toBeGreaterThan(directives.y);
    await expectNoOverflow(page);
  });

  test('a lost connection is said, and the old numbers stay faded', async ({ page }) => {
    const live = await marketSocket(page);
    await open(page, '/details');
    const gainers = panel(page, 'Top gainers');
    await expect(gainers).toContainText('ZEC');
    await live.drop();
    await expect(gainers.getByTestId('freshness')).toHaveText('Reconnecting, prices not live');
    await expect(gainers).toContainText('ZEC');
    await expect(page.locator('market-panel[panel=gainers]')).toHaveAttribute('data-stale', '');
  });
});

test.describe('in a window of its own', () => {
  test('a panel pops out, updates there, and has no header', async ({ page, context }) => {
    const live = await marketSocket(page);
    await open(page, '/details');
    const [win] = await Promise.all([
      context.waitForEvent('page'),
      panel(page, 'Sectors').getByRole('button', { name: 'Open Sectors in its own window' }).click(),
    ]);
    await expect(win).toHaveURL(/\/markets\/sectors$/);
    await expect(win).toHaveTitle('Sectors');
    await expect(win.locator('app-header')).toBeHidden();
    await expect(panel(win, 'Sectors')).toContainText('+0.62%');
    const next = message();
    next.sectors.stocks[0].change_24h = 0.0199;
    live.send(next);
    await expect(panel(win, 'Sectors')).toContainText('+1.99%');
    await expect(panel(win, 'Sectors').getByRole('button', { name: /own window/ })).toBeHidden();
    // Its place is remembered for next time (read once a second; the test's clock is stopped).
    await win.clock.runFor(1500);
    await expect.poll(() => win.evaluate(() => localStorage.getItem('market-window:sectors'))).toContain('"width"');
  });

  test('one button opens all six, and a blocked window is explained', async ({ page, context }) => {
    await marketSocket(page);
    await freeze(page);
    await page.goto('/markets');
    await expect(panel(page, 'Regions')).toContainText('South Korea');
    await page.getByRole('button', { name: 'Open every panel in its own window' }).click();
    await expect.poll(() => context.pages().length).toBe(7);
    expect(context.pages().slice(1).map((p) => new URL(p.url()).pathname).sort()).toEqual(
      ['funds', 'gainers', 'losers', 'pulse', 'regions', 'sectors'].map((p) => `/markets/${p}`)
    );
    await page.evaluate(() => (window.open = () => null));
    await page.getByRole('button', { name: 'Open every panel in its own window' }).click();
    await expect(page.getByRole('status').first()).toHaveText(/blocked 6 of 6 windows\. Allow pop-ups/);
  });

  test('an unknown panel says so', async ({ page }) => {
    await open(page, '/markets/nonsense');
    await expect(page.getByText('There is no market panel at this address.')).toBeVisible();
  });
});

test('the markets page, screenshot', async ({ page }) => {
  await marketSocket(page);
  await open(page, '/markets');
  await expect(panel(page, 'Regions')).toContainText('South Korea');
  await expectNoOverflow(page);
  await expect(page).toHaveScreenshot('markets.png', { fullPage: true });
});
