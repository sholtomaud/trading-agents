import { test, expect, type Page, type WebSocketRoute } from '@playwright/test';
import { EMPTY_URL } from './servers.ts';

// A fixed "today" so the page header and every timer are deterministic. The clock is paused:
// reconnect timers only fire when a test advances it.
const NOW = new Date('2026-12-16T09:30:00Z');

async function freeze(page: Page) {
  await page.clock.install({ time: NOW });
  await page.clock.pauseAt(NOW);
}

/** Relays /ws to the real server and lets the test inject messages into the same stream. */
async function relay(page: Page) {
  const sockets: WebSocketRoute[] = [];
  let lastSeq = 0;
  await page.routeWebSocket(/\/ws$/, (ws) => {
    sockets.push(ws);
    const server = ws.connectToServer();
    server.onMessage((m) => {
      lastSeq = Math.max(lastSeq, JSON.parse(String(m)).seq);
      ws.send(m);
    });
  });
  return {
    get count() {
      return sockets.length;
    },
    /** Sends a message with the next seq (plus `skip`) on the newest connection. */
    send(type: string, data: unknown, skip = 0) {
      lastSeq += 1 + skip;
      sockets.at(-1)!.send(JSON.stringify({ v: 0, type, seq: lastSeq, ts: NOW.toISOString(), data }));
    },
    close() {
      return sockets.at(-1)!.close();
    },
  };
}

const kpi = (page: Page, label: string) => page.getByRole('group', { name: label });
const card = (page: Page, name: string) => page.getByRole('article', { name });

test.describe('loaded (golden fixtures)', () => {
  test.beforeEach(async ({ page }) => {
    await freeze(page);
    await page.goto('/trials');
    await expect(page.getByTestId('connection')).toHaveText('Live');
  });

  test('header, KPI row and a card per trial', async ({ page }) => {
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Seed trials');
    await expect(page.getByTestId('subtitle')).toHaveText(
      'Wednesday, December 16, 2026 · paper trials marked to the close of 2026-12-15'
    );
    await expect(kpi(page, 'Paper P&L')).toContainText('−$1,067');
    await expect(kpi(page, 'Paper P&L')).toContainText('−3.56% on $30,000 paper capital');
    await expect(kpi(page, 'Trials running')).toContainText('3');
    await expect(kpi(page, 'Open paper positions')).toContainText('across 1 trial');
    await expect(kpi(page, 'Data as of')).toContainText('2026-12-15');
    await expect(page.getByRole('article')).toHaveCount(3);

    const hourly = card(page, 'velez-agent hourly 5x');
    await expect(hourly.getByTestId('equity')).toHaveText('$8,958');
    await expect(hourly.getByTestId('pnl')).toHaveText('−$1,042 −10.42%');
    await expect(hourly.getByTestId('pnl')).toHaveClass(/down/);
    await expect(hourly).toContainText('Day 13 of 90');
    await expect(hourly).toContainText('since 2026-12-02');
    await expect(hourly.locator('svg.sparkline path.equity')).toHaveCount(1);
    await expect(hourly.locator('svg.sparkline path.benchmark')).toHaveCount(1);

    const carry = card(page, 'funding carry BTC+ETH');
    await expect(carry.getByTestId('equity')).toHaveText('$9,975');
    await expect(carry.getByTestId('estimated')).toHaveText('estimated funding');
    await expect(carry.getByTestId('caveat')).toContainText('Market-neutral carry');
    await expect(carry).toContainText('Day 9 of 90');

    await expect(card(page, 'trend 1d (BTC or cash)').getByTestId('pnl')).toHaveText('$0 +0.00%');
  });

  test('open positions and recent activity', async ({ page }) => {
    const positions = page.getByRole('region', { name: 'Open positions' });
    await expect(positions.getByRole('listitem')).toHaveCount(2);
    await expect(positions).toContainText('BTC · entry $46,429 · $5,000 notional');
    await expect(positions).toContainText('ETH · entry $1,432 · $5,000 notional');

    const activity = page.getByRole('region', { name: 'Recent activity' });
    await expect(activity.getByRole('listitem')).toHaveCount(8);
    await expect(activity.getByRole('listitem').first()).toContainText(
      'trend 1d (BTC or cash) marked 2026-12-15 at $10,000.00.'
    );
    await expect(activity.getByRole('link', { name: 'All events' })).toHaveAttribute('href', '/events');
  });

  test('accessibility tree of the KPI row', async ({ page }) => {
    await expect(page.getByRole('region', { name: 'Summary' })).toMatchAriaSnapshot(`
      - region "Summary":
        - group "Paper P&L":
          - text: Paper P&L −$1,067 −3.56% on $30,000 paper capital
        - group "Trials running":
          - text: Trials running 3 real Binance data, after freeze
        - group "Open paper positions":
          - text: Open paper positions 2 across 1 trial
        - group "Data as of":
          - text: Data as of 2026-12-15 feed ok
    `);
  });

  test('screenshot at 1280 × 800', async ({ page }) => {
    await expect(page).toHaveScreenshot('home-loaded.png', { fullPage: true });
  });

  test('fits a 390 px phone without sideways scrolling', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    await expect(page).toHaveScreenshot('home-loaded-390.png', { fullPage: true });
  });
});

test.describe('waiting for the first day (no run files)', () => {
  test.use({ baseURL: EMPTY_URL });

  test('every trial waits, nothing is open', async ({ page }) => {
    await freeze(page);
    await page.goto('/trials');
    await expect(page.getByTestId('connection')).toHaveText('Live');
    await expect(page.getByTestId('subtitle')).toHaveText(
      'Wednesday, December 16, 2026 · waiting for the first complete day'
    );
    await expect(kpi(page, 'Paper P&L')).toContainText('no completed day yet');
    await expect(kpi(page, 'Trials running')).toContainText('3 waiting for first full day');
    await expect(page.getByText('Waiting for the first full day')).toHaveCount(3);
    await expect(card(page, 'velez-agent hourly 5x')).toContainText('Day 0 of 90');
    await expect(page.getByRole('region', { name: 'Open positions' })).toContainText('No open positions');
    await expect(page.getByRole('region', { name: 'Recent activity' }).getByRole('listitem')).toHaveCount(3);
    await expect(page).toHaveScreenshot('home-waiting.png', { fullPage: true });
  });
});

test.describe('server offline', () => {
  test('no connection at all', async ({ page }) => {
    await freeze(page);
    await page.routeWebSocket(/\/ws$/, (ws) => ws.close());
    await page.goto('/');
    await expect(page.getByTestId('connection')).toHaveText('Offline · retry in 1 s');
    await expect(page.getByRole('alert')).toContainText('Server offline');
    await expect(page.getByRole('article')).toHaveCount(0);
    await expect(page.getByTestId('ticker')).toContainText('BTC —');
    await expect(page).toHaveScreenshot('home-offline.png', { fullPage: true });
  });

  test('a dropped connection keeps the last data and retries with backoff', async ({ page }) => {
    await freeze(page);
    const ws = await relay(page);
    await page.goto('/trials');
    await expect(page.getByTestId('connection')).toHaveText('Live');
    await ws.close();
    await expect(page.getByTestId('connection')).toHaveText('Offline · retry in 1 s');
    await expect(page.getByRole('article')).toHaveCount(3);
    await expect(page.getByRole('status')).toContainText('Showing the last data received');
    await page.clock.runFor(1000);
    await expect(page.getByTestId('connection')).toHaveText('Live');
    expect(ws.count).toBe(2);
  });
});

test.describe('stream', () => {
  test('the ticker shows prices from price messages', async ({ page }) => {
    await freeze(page);
    const ws = await relay(page);
    await page.goto('/');
    await expect(page.getByTestId('connection')).toHaveText('Live');
    await expect(page.getByTestId('ticker')).toHaveText('BTC — ETH —');
    ws.send('price', { symbol: 'BTCUSDT', t: NOW.toISOString(), close: 48240.18 });
    ws.send('price', { symbol: 'ETHUSDT', t: NOW.toISOString(), close: 1431.96 });
    await expect(page.getByTestId('ticker')).toHaveText('BTC $48,240.18 ETH $1,431.96');
  });

  test('a seq gap drops the state and resyncs from a fresh snapshot', async ({ page }) => {
    await freeze(page);
    const ws = await relay(page);
    await page.goto('/trials');
    await expect(page.getByTestId('connection')).toHaveText('Live');
    ws.send('heartbeat', {}, 1);
    await expect(page.getByTestId('connection')).toHaveText('Connecting');
    await page.clock.runFor(1000);
    await expect(page.getByTestId('connection')).toHaveText('Live');
    await expect(page.getByRole('article')).toHaveCount(3);
    expect(ws.count).toBe(2);
  });
});

test.describe('navigation', () => {
  test.beforeEach(async ({ page }) => {
    await freeze(page);
  });

  for (const [link, path, heading] of [
    ['Seed trials', '/trials', 'Seed trials'],
    ['Events', '/events', 'Events'],
  ]) {
    test(`${link} tab`, async ({ page }) => {
      await page.goto('/details');
      await page.getByRole('navigation').getByRole('link', { name: link }).click();
      await expect(page).toHaveURL(path);
      await expect(page.getByRole('heading', { level: 1 })).toHaveText(heading);
      await expect(page.getByRole('navigation').getByRole('link', { name: link })).toHaveAttribute(
        'aria-current',
        'page'
      );
    });
  }

  test('a card links to its trial page', async ({ page }) => {
    await page.goto('/trials');
    await card(page, 'trend 1d (BTC or cash)').getByRole('link', { name: 'trend 1d (BTC or cash)' }).click();
    await expect(page).toHaveURL('/trials/trend_1d');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('trend 1d (BTC or cash)');
  });

  test('an unknown path shows not found, with the header still there', async ({ page }) => {
    await page.goto('/nowhere');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Page not found');
    await expect(page.getByRole('navigation').getByRole('link', { name: 'Fund' })).toBeVisible();
  });
});
