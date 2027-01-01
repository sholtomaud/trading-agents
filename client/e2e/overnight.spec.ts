import { test, expect, type Page } from '@playwright/test';
import type { Overnight } from '../../contract/types.ts';
import { open } from './page-helpers.ts';

// Can the CEO go to sleep? Under "Your money": one sentence, three small charts, and the checks, the worst
// plausible night and the last 12 hours a click away. It says where the server runs and which market is traded.

const panel = (page: Page) => page.getByRole('region', { name: 'Tonight' });

test('CEO: tonight says in one sentence whether it is safe to leave, with three charts', async ({ page, request }) => {
  const d = (await (await request.get('/api/overnight')).json()) as Overnight;
  await open(page, '/details');
  const p = panel(page);
  await expect(p.getByTestId('verdict')).toHaveText(d.verdict.text);
  await expect(p.locator('figcaption')).toHaveText([
    'Fund against holding BTC',
    'Fall from peak against the limit',
    'Cash runway after costs and salary',
  ]);
  await expect(p.getByRole('img', { name: /Fund value after costs against the same money held in BTC/ })).toBeVisible();
  await expect(p.getByRole('img', { name: /Fall from peak against the 10% loss limit/ })).toBeVisible();
  await expect(p.getByTestId('night-checks')).toBeHidden();
  await p.getByText('Why, the worst night and the last 12 hours').click();
  const checks = p.getByTestId('night-checks');
  await expect(checks.getByRole('term')).toHaveText(d.checks.map((c) => c.label));
  await expect(checks).toContainText('127.0.0.1');
  await expect(checks).toContainText('Binance only');
  await expect(p.getByTestId('night-worst')).toContainText('next daily close');
  await expect(p.getByTestId('night-recap')).toContainText(d.recap.text);
  await expect(p).not.toContainText(/paper/i);
  // after "Your money", before the plain-words briefing
  const order = await page.locator('main').evaluate((m) => {
    const [own, night, brief] = ['owner-answers', 'overnight-panel', 'fund-briefing'].map((s) => m.querySelector(s)!);
    const after = (a: Element, b: Element) => !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    return after(own, night) && after(night, brief);
  });
  expect(order).toBe(true);
});
