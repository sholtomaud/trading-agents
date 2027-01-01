import { test, expect, type Page } from '@playwright/test';
import type { Owner } from '../../contract/types.ts';
import { open } from './page-helpers.ts';
import { SETTINGS_URL } from './servers.ts';

// The owner's money questions lead the CEO page: what the fund started with and where that is set, what it
// is worth, whether to put more in, whether it can pay a salary, and whether it is trading. The fund pays
// costs and salary in the simulation exactly as it will in production, so no answer is "it is only paper".

const QUESTIONS = ['start', 'worth', 'add', 'salary', 'trading'];
const panel = (page: Page) => page.getByRole('region', { name: 'Your money' });

test('CEO: the money questions come first, answered now, with no "paper" excuse', async ({ page, request }) => {
  const owner = (await (await request.get('/api/owner')).json()) as Owner;
  expect(owner.answers.map((a) => a.key)).toEqual(QUESTIONS);
  await open(page, '/details');
  const p = panel(page);
  await expect(p.getByRole('term')).toHaveText(owner.answers.map((a) => a.question));
  await expect(p.locator('.owner-answer')).toHaveText(owner.answers.map((a) => a.answer));
  await expect(p).not.toContainText(/paper/i);
  await expect(p.locator('[data-key="start"]')).toContainText('$20,000');
  // before the plain-words briefing and the numbers
  const order = await page.locator('main').evaluate((m) => {
    const own = m.querySelector('owner-answers');
    const brief = m.querySelector('fund-briefing');
    return !!own && !!brief && !!(own.compareDocumentPosition(brief) & Node.DOCUMENT_POSITION_FOLLOWING);
  });
  expect(order).toBe(true);
});

test.describe('recording money (a server of its own)', () => {
  test.use({ baseURL: SETTINGS_URL });

  test('money put in shows in the list and the answers; a bad amount says why', async ({ page }) => {
    await open(page, '/details');
    const p = panel(page);
    await p.getByText('Put money in or take it out').click();
    await p.getByRole('button', { name: 'Record' }).click();
    await expect(p.getByRole('status')).toHaveText('Enter an amount in dollars, more than 0.');
    await p.getByLabel('Amount (USD)').fill('1,500');
    await p.getByLabel('Note').fill('top up');
    await p.getByRole('button', { name: 'Record' }).click();
    await expect(p.getByRole('status')).toContainText('Recorded money in');
    await expect(p.getByTestId('flows')).toContainText('+$1,500');
    await expect(p.getByTestId('flows')).toContainText('top up');
    await expect(p.locator('[data-key="start"]')).toContainText('you put in $1,500');
    await p.getByLabel('Take out').check();
    await p.getByLabel('Amount (USD)').fill('999999999');
    await p.getByRole('button', { name: 'Record' }).click();
    await expect(p.getByRole('status')).not.toHaveText(/Recorded/);
  });
});
