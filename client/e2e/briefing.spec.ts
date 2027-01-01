import { test, expect, type Page } from '@playwright/test';
import type { Fund } from '../../contract/types.ts';
import { open } from './page-helpers.ts';

// The fund in plain words, in the full report. On the golden fixtures no strategy has
// enough forward days to rank, so every trader holds cash: the briefing has to say so, and why.

const brief = (page: Page) => page.getByRole('region', { name: 'In plain words' });
const TITLES = ['Where the money is', 'Last decision', 'Why it is quiet', 'How it is doing', 'How fresh this is'];

for (const path of ['/details']) {
  test(`${path}: the briefing comes first and says what the fund is doing`, async ({ page, request }) => {
    const fund = (await (await request.get('/api/fund')).json()) as Fund;
    await open(page, path);
    const b = brief(page);
    await expect(b.getByTestId('brief-summary')).toHaveText(fund.briefing!.summary);
    await expect(b.getByRole('term')).toHaveText(TITLES);
    await expect(b).toContainText('in cash');
    await expect(b).toContainText('too short to judge');
    // above everything else in the page's main content
    const first = await page.locator('main').evaluate((m) => {
      const head = m.querySelector('.page-head');
      const brief = m.querySelector('fund-briefing');
      return !!head && !!brief && !!(head.compareDocumentPosition(brief) & Node.DOCUMENT_POSITION_FOLLOWING);
    });
    expect(first).toBe(true);
  });
}

test('Compare floors: the fund Sharpe waits for enough forward days instead of showing noise', async ({ page }) => {
  await open(page, '/floors');
  const tile = page.getByRole('region', { name: 'The fund' }).getByRole('group', { name: 'Forward Sharpe', exact: true });
  await expect(tile).toContainText('Too early');
  await expect(tile).toContainText(/\d+ of 90 forward days/);
});

test('Full report: no costs entered reads as "Costs not set", not a runway or a cash flow', async ({ page }) => {
  await open(page, '/details');
  const runway = page.getByTestId('indicators').getByRole('group', { name: 'Runway' });
  await expect(runway.getByTestId('value')).toHaveText('Costs not set');
  await expect(runway).not.toContainText('.ini');
  const cash = page.getByTestId('indicators').getByRole('group', { name: 'Net cash flow, 30 days' });
  await expect(cash.getByTestId('value')).toHaveText('Costs not set');
});

test('the briefing hides when the fund is unavailable', async ({ page }) => {
  await page.route('**/api/fund', (r) => r.fulfill({ status: 503, body: '{"detail":"starting"}' }));
  await open(page, '/details');
  await expect(page.getByRole('region', { name: 'Tonight' })).toBeVisible();
  await expect(brief(page)).toHaveCount(0);
});

test('the briefing and the live strip have different names, so each can be found on its own', async ({ page }) => {
  await open(page, '/details');
  await expect(brief(page)).toBeVisible();
  await expect(page.getByRole('region', { name: 'Right now' })).toHaveCount(0); // the live strip, hidden without a feed
});
