import { test, expect } from '@playwright/test';
import type { Fund, FundStart } from '../../contract/types.ts';
import { expectNoOverflow, open } from './page-helpers.ts';
import { SETTINGS_URL } from './servers.ts';

// Starting the fund again, in Settings. It changes the fund, so it runs on the server whose data is its own
// (settings.ini), and the golden server is only read.

test('a wrong amount is flagged and nothing is sent', async ({ page }) => {
  let posted = 0;
  page.on('request', (r) => {
    if (r.method() === 'POST' && r.url().includes('/api/fund/start')) posted += 1;
  });
  await open(page, '/ceo/settings?form=start');
  const box = page.locator('fund-restart');
  await expect(box.getByTestId('started')).toContainText('started with $20,000');
  await expect(box.getByLabel('Directional floor (USD)')).toBeFocused();
  await box.getByLabel('Directional floor (USD)').fill('0');
  await box.getByRole('button', { name: 'Start again' }).click();
  await expect(box.getByLabel('Directional floor (USD)')).toHaveAttribute('aria-invalid', 'true');
  await box.getByLabel('Directional floor (USD)').fill('5,000');
  await expect(box.getByTestId('total')).toHaveText('Total $15,000');
  await box.getByRole('button', { name: 'Start again' }).click();
  await expect(box.getByRole('status')).toContainText('Start again with $15,000');
  await box.getByRole('button', { name: 'Cancel' }).click();
  await expect(box.getByRole('button', { name: 'Start again', exact: true })).toBeVisible();
  expect(posted).toBe(0);
});

test.describe('on a server of its own', () => {
  test.use({ baseURL: SETTINGS_URL });

  test('new amounts and a start date change every figure, and the fund before is kept', async ({ page, request }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, '/ceo/settings');
    const box = page.locator('fund-restart');
    await box.getByText('Choose new starting points').click();
    await box.getByLabel('Directional floor (USD)').fill('30,000');
    await box.getByLabel('Market-neutral floor (USD)').fill('5000');
    await box.getByLabel('Count from the close of').fill('2026-12-10');
    await box.getByRole('button', { name: 'Start again' }).click();
    await box.getByRole('button', { name: 'Yes, start again' }).click();
    await expect(box.getByRole('status')).toHaveText('Started again. Every page now counts from here.');
    await expect(box.getByTestId('started')).toContainText('started with $35,000 on Dec 10, 2026');
    await expect(box.getByRole('table', { name: 'Earlier funds' })).toContainText('$20,000');
    await expectNoOverflow(page);
    const s = (await (await request.get('/api/fund/start')).json()) as FundStart;
    expect(s.total).toBe(35000);
    const f = (await (await request.get('/api/fund')).json()) as Fund;
    expect([f.capital, f.forward.days]).toEqual([35000, 5]);
  });
});
