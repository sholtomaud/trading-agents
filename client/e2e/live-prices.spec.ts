import { test, expect, type Page, type WebSocketRoute } from '@playwright/test';
import type { LiveMessage } from '../../contract/types.ts';
import { NOW, expectNoOverflow, freeze, open } from './page-helpers.ts';

// /ws/live: prices and the fund marked to them reach the page over the socket, with no poll and no reload.

/** Answers /ws/live from the test. */
async function liveSocket(page: Page) {
  const sockets: WebSocketRoute[] = [];
  await page.routeWebSocket(/\/ws\/live$/, (ws) => void sockets.push(ws));
  return {
    sockets,
    send: (m: LiveMessage) => sockets.at(-1)!.send(JSON.stringify(m)),
  };
}

const message = (sol: number, over: Partial<LiveMessage> = {}): LiveMessage => ({
  v: 0, ts: NOW.toISOString(), feed: 'ok', feed_kind: 'binance', simulated: false, live: true,
  prices: [
    { symbol: 'SOLUSDT', price: sol, open_24h: 100, t: NOW.toISOString() },
    { symbol: 'DOGEUSDT', price: 0.13421, open_24h: 0.13, t: NOW.toISOString() },
  ],
  fund: {
    mark_date: '2026-12-15', mark_equity: 20000, pnl: (sol - 100) * 5, equity: 20000 + (sol - 100) * 5, open: 1, flat: 2, unknown: 0,
    floors: [
      { id: 'directional', name: 'Directional', mark_equity: 10000, pnl: (sol - 100) * 5, equity: 10000 + (sol - 100) * 5 },
      { id: 'market_neutral', name: 'Market-neutral', mark_equity: 10000, pnl: 0, equity: 10000 },
    ],
    strategies: [
      { id: 'breakout-x', name: 'breakout · x', floor: 'directional', hedged: false, mark_equity: 10000, fund_dollars: 5000,
        pnl: (sol - 100) * 10, return_pct: (sol - 100) / 10,
        positions: [{ symbol: 'SOLUSDT', side: 'long', units: 10, price: sol, exposure: sol * 10 }] },
    ],
  },
  ...over,
});

const strip = (page: Page) => page.getByRole('region', { name: 'Right now' });
const pnl = (page: Page) => strip(page).getByRole('group', { name: 'Since the last daily mark' });

for (const path of ['/details']) {
  test(`prices and P&L move on ${path} with each message`, async ({ page }) => {
    await freeze(page);
    const live = await liveSocket(page);
    let polls = 0;
    await page.route('**/api/ticker', (route) => {
      polls += 1;
      return route.fulfill({ json: { feed: 'ok', items: [] } });
    });
    await page.goto(path);
    await expect(page.getByTestId('connection')).toHaveText('Live');
    live.send(message(101));
    await expect(pnl(page)).toContainText('+$5.00');
    await expect(strip(page).getByTestId('live-status')).toHaveText('Live');
    const sol = page.getByTestId('price-tape').locator('ul:not([aria-hidden]) [data-sym="SOLUSDT"]');
    await expect(sol).toContainText('$101.00');
    await expect(page.getByTestId('price-tape')).toContainText('$0.13421');
    const before = polls;
    live.send(message(98));
    await expect(pnl(page)).toContainText('−$10.00');
    await expect(strip(page).getByTestId('live-pnl')).toHaveText('−$20.00');
    await expect(sol).toContainText('$98.00');
    await page.clock.runFor(61_000 - 20_000);
    expect(polls).toBe(before); // the 30 s poll is not needed while the socket delivers
  });
}

test('a dropped socket says so, reconnects and carries on', async ({ page }) => {
  await freeze(page);
  const live = await liveSocket(page);
  await page.goto('/details');
  await expect(page.getByTestId('connection')).toHaveText('Live');
  live.send(message(101));
  await expect(pnl(page)).toContainText('+$5.00');
  await live.sockets[0].close();
  await expect(strip(page).getByTestId('live-status')).toHaveText('Reconnecting, prices not live');
  await page.clock.runFor(1000);
  await expect.poll(() => live.sockets.length).toBe(2);
  live.send(message(103));
  await expect(pnl(page)).toContainText('+$15.00');
  await expect(strip(page).getByTestId('live-status')).toHaveText('Live');
});

test('a dead feed shows dashes, not old numbers', async ({ page }) => {
  await freeze(page);
  const live = await liveSocket(page);
  await page.goto('/details');
  await expect(page.getByTestId('connection')).toHaveText('Live');
  const m = message(101, { feed: 'down', live: false });
  m.fund!.pnl = m.fund!.equity = null;
  live.send(m);
  await expect(strip(page).getByTestId('live-status')).toHaveText('Feed down, reconnecting');
  await expect(pnl(page)).toContainText('—');
});

test('a server without a feed shows no live strip', async ({ page }) => {
  await open(page, '/details');
  await expect(strip(page)).toBeHidden();
});

test('fits a 390 px phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await freeze(page);
  const live = await liveSocket(page);
  await page.goto('/details');
  await expect(page.getByTestId('connection')).toHaveText('Live');
  live.send(message(101));
  await expect(pnl(page)).toBeVisible();
  await expectNoOverflow(page);
});
