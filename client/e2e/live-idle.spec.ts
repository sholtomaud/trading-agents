import { test, expect, type WebSocketRoute } from '@playwright/test';
import type { LiveMessage } from '../../contract/types.ts';
import { NOW, expectNoOverflow, freeze } from './page-helpers.ts';

// "Right now" lists the strategies in cash with their reason. The message is made up and stands for no result.

const MESSAGE: LiveMessage = {
  v: 0, ts: NOW.toISOString(), feed: 'ok', feed_kind: 'binance', simulated: false, live: true, prices: [],
  fund: {
    mark_date: '2026-12-15', mark_equity: 20000, pnl: -5, equity: 19995, open: 0, flat: 1, unknown: 0, floors: [], strategies: [], trades: 1,
    idle: [{ id: 'breakout-x', name: 'breakout · x', floor: 'directional', fund_dollars: 5000, fund_pnl: -5, trades: 1,
      waiting_for: 'it buys BTC if a 4h bar closes above $50,000.00', next_decision_at: '2026-12-16T12:00:00Z' }],
  },
};

test('a strategy in cash says why and when it decides next', async ({ page }) => {
  await freeze(page);
  const sockets: WebSocketRoute[] = [];
  await page.routeWebSocket(/\/ws\/live$/, (ws) => void sockets.push(ws));
  await page.goto('/details');
  await expect(page.getByTestId('connection')).toHaveText('Live');
  sockets.at(-1)!.send(JSON.stringify(MESSAGE));
  const row = page.getByRole('table', { name: 'Strategies in cash and what they wait for' }).locator('tbody tr');
  await expect(row).toHaveCount(1);
  await expect(row).toContainText('It buys BTC if a 4h bar closes above $50,000.00.');
  await expect(row).toContainText('Dec 16 12:00 UTC');
  await expect(row).toContainText('−$5.00');
  await expect(page.getByTestId('live-summary')).toContainText('1 trade since the last daily mark.');
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoOverflow(page);
});
