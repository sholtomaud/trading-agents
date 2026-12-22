import { test, expect, type Page } from '@playwright/test';
import type { Desk, DeskDetail } from '../../contract/types.ts';
import { expectNoOverflow, open } from './page-helpers.ts';

// "Trading now" on a strategy's page (GET /api/desk/strategies). The golden server has the desk off;
// the live answers here are made up in the test and stand for no result.

const DETAIL: DeskDetail = {
  id: 'hourly_5x', name: 'velez-agent hourly 5x', floor: 'directional', family: 'velez_gate', status: 'holding', reason: null,
  interval: '1h', cadence: 'every hour', last_decision_at: '2026-12-16T03:00:00Z', next_decision_at: '2026-12-16T04:00:00Z',
  late: false, equity: 9000, trade_count: 1, live: true,
  legs: [{ strategy_id: 'hourly_5x', floor: 'directional', symbol: 'BTCUSDT', market: 'spot', side: 'long', units: 0.1,
    notional: 4500, share: 0.5, entry_time: '2026-12-16T02:00:00Z', entry_price: 45000, mark_price: 45000, ref_price: 45000,
    spot_ref_price: null, as_of: '2026-12-16T03:00:00Z' }],
  trades: [{ symbol: 'BTCUSDT', side: 'long', entry_at: '2026-12-16T03:00:00Z', exit_at: null, entry_price: 45000,
    exit_price: null, notional: 4500, pnl: null, exposure_after: null, recorded_at: '2026-12-16T03:00:01Z' }],
};

async function mock(page: Page, detail: DeskDetail) {
  const desk: Desk = { enabled: true, live: true, strategies: [detail] };
  await page.route('**/api/desk/strategies', (r) => r.fulfill({ json: desk }));
  await page.route('**/api/desk/strategies/*', (r) => r.fulfill({ json: detail }));
}
const panel = (page: Page) => page.getByRole('region', { name: 'Trading now' });

test('a strategy on the desk shows its own pace, position and trades', async ({ page }) => {
  await mock(page, DETAIL);
  await open(page, '/strategies/hourly_5x');
  await expect(panel(page)).toBeVisible();
  await expect(panel(page)).toContainText('Every hour');
  await expect(panel(page)).toContainText('Dec 16 04:00 UTC');
  await expect(panel(page)).toContainText('Long $4,500 of BTCUSDT (50.0% of its equity)');
  const row = page.getByRole('table', { name: 'Latest paper trades' }).locator('tbody tr');
  await expect(row).toHaveCount(1);
  await expect(row).toContainText('Open');
  await expect(panel(page).locator('dt', { hasText: 'Decides' })).toHaveAttribute('data-glossary', 'cadence');
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoOverflow(page);
});

test('one that waits says what for', async ({ page }) => {
  await mock(page, { ...DETAIL, status: 'waiting', reason: 'no BTCUSDT perp prices yet', legs: [], trades: [], equity: null });
  await open(page, '/strategies/hourly_5x');
  await expect(page.getByTestId('desk-line')).toHaveText('Waiting: no BTCUSDT perp prices yet.');
});

test('with the desk off there is no panel', async ({ page }) => {
  await open(page, '/strategies/hourly_5x');
  await expect(page.getByTestId('status')).toBeVisible();
  await expect(panel(page)).toBeHidden();
});
