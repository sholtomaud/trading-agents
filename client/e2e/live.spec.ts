import { test, expect, type Page } from '@playwright/test';
import { LIVE_URL } from './servers.ts';

// Work package 4: what the server pushes on /ws reaches the page without a reload.
const NOW = new Date('2026-12-16T09:30:00Z');

async function freeze(page: Page) {
  await page.clock.install({ time: NOW });
  await page.clock.pauseAt(NOW);
}

const card = (page: Page, name: string) => page.getByRole('article', { name });

test.describe('live updates from the server', () => {
  test.use({ baseURL: LIVE_URL });

  test('a refresh for a new day updates a trial card without reloading the page', async ({ page, request }) => {
    test.setTimeout(120_000);
    await freeze(page);
    await page.goto('/trials');
    await expect(page.getByTestId('connection')).toHaveText('Live');

    // The server's first refresh (market cut off at 2026-12-14) may land after the page loads.
    const carry = card(page, 'funding carry BTC+ETH');
    await expect(carry.getByTestId('equity')).toHaveText('$9,976', { timeout: 60_000 });
    await expect(page.getByTestId('subtitle')).toContainText('marked to the close of 2026-12-14');
    await page.evaluate(() => Object.assign(window, { sameDocument: true }));

    const moved = await request.post('/api/dev/market', { data: { cutoff: '2026-12-15' } });
    expect(moved.status()).toBe(202);

    await expect(carry.getByTestId('equity')).toHaveText('$9,975', { timeout: 60_000 });
    await expect(page.getByTestId('subtitle')).toContainText('marked to the close of 2026-12-15');
    await expect(page.getByRole('region', { name: 'Recent activity' })).toContainText(
      'funding carry BTC+ETH marked 2026-12-15 at $9,975.23.'
    );
    await expect(page.getByTestId('connection')).toHaveText('Live');
    expect(await page.evaluate(() => (window as unknown as { sameDocument?: boolean }).sameDocument)).toBe(true);
  });
});

test.describe('seq gaps', () => {
  test('a skipped seq makes the page fetch a fresh snapshot', async ({ page }) => {
    await freeze(page);
    const firstTypes: string[] = [];
    const sockets: { send(m: string): void }[] = [];
    let lastSeq = 0;
    await page.routeWebSocket(/\/ws$/, (ws) => {
      sockets.push(ws);
      let first = true;
      ws.connectToServer().onMessage((m) => {
        const msg = JSON.parse(String(m));
        if (first) firstTypes.push(msg.type);
        first = false;
        lastSeq = Math.max(lastSeq, msg.seq);
        ws.send(m);
      });
    });
    await page.goto('/');
    await expect(page.getByTestId('connection')).toHaveText('Live');
    expect(firstTypes).toEqual(['snapshot']);

    lastSeq += 2; // skip one
    sockets.at(-1)!.send(JSON.stringify({ v: 0, type: 'heartbeat', seq: lastSeq, ts: NOW.toISOString(), data: {} }));
    await expect(page.getByTestId('connection')).toHaveText('Connecting');
    await page.clock.runFor(1000);
    await expect(page.getByTestId('connection')).toHaveText('Live');
    expect(sockets).toHaveLength(2);
    expect(firstTypes).toEqual(['snapshot', 'snapshot']);
  });
});
