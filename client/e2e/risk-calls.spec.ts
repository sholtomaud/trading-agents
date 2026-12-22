import { test, expect, type Page } from '@playwright/test';
import type { FloorRiskCalls } from '../../contract/types.ts';
import { expectNoOverflow, open } from './page-helpers.ts';

// What each trader decided about its own risk. The made-up answers exercise the panel only.

const panel = (page: Page) => page.getByRole('region', { name: 'Risk decisions by the traders' });
const base = {
  date: '2026-12-22', kept: 1, hedge: 0, hedge_usd: 0, invested: 1, fall: 0.06, drawdown_limit: 0.1, leverage: 1, leverage_limit: 3,
};
const cut = { ...base, trader_id: 'directional-top1', trader_name: 'Directional Top 1', action: 'cut' as const, kept: 0.75, reason: 'It sells down to 75%.' };
const hedge = { ...base, trader_id: 'directional-top3', trader_name: 'Directional Top 3', action: 'hedge' as const, hedge: 0.2, hedge_usd: 400, reason: 'It shorts BTC.' };
const CALLS: FloorRiskCalls = {
  floor: 'directional', deciding: true, since: '2026-12-20', summary: 'At the close of 2026-12-22, of 2 traders: 1 cut positions, 1 hedged.',
  traders: [cut, hedge], history: [cut, hedge], rules: ['Each trader decides once a day.'],
};

test('before the first decision the panel says when it comes', async ({ page }) => {
  await open(page, '/floors/directional');
  await expect(panel(page)).toContainText('first risk decisions');
  await expect(panel(page).getByRole('table')).toHaveCount(0);
});

test('every trader shows its decision and its reason', async ({ page }) => {
  await page.route('**/api/floors/directional/risk-calls', (r) => r.fulfill({ json: CALLS }));
  await open(page, '/floors/directional');
  const rows = panel(page).getByRole('table', { name: 'Latest risk decisions' }).getByRole('row');
  await expect(rows.nth(1)).toContainText('Cut to 75%');
  await expect(rows.nth(1)).toContainText('It sells down to 75%.');
  await expect(rows.nth(2)).toContainText('Hedged $400');
  await expect(rows.nth(1).getByRole('link')).toHaveAttribute('href', '/traders/directional-top1');
  await panel(page).getByText('How they decide').click();
  await expect(panel(page)).toContainText('Each trader decides once a day.');
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoOverflow(page);
});

test('when the decisions cannot be read the rest of the page still loads', async ({ page }) => {
  await page.route('**/api/floors/directional/risk-calls', (r) => r.fulfill({ status: 500, json: {} }));
  await open(page, '/floors/directional');
  await expect(panel(page)).toContainText('could not be read');
  await expect(page.getByRole('region', { name: 'Positions, risk and hedging' })).toBeVisible();
});
