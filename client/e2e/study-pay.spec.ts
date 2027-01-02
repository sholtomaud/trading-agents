import fs from 'node:fs';
import { test, expect, type Page } from '@playwright/test';
import type { GlossaryEntry, StudyPay } from '../../contract/types.ts';
import { STUDIES_URL } from './servers.ts';
import { expectNoOverflow, open } from './page-helpers.ts';

// "Can the fund pay you?" on a study's page (docs/simulations.md), from a recorded answer (e2e/studies/*.json).

test.use({ baseURL: STUDIES_URL });

const recorded = (name: string) => fs.readFileSync(`${import.meta.dirname}/studies/${name}.json`, 'utf8');
const pay = JSON.parse(recorded('pay')) as StudyPay;

/** Answers the page's requests and returns the goals it asked about ('' for the one in the settings). */
async function answers(page: Page, answer: StudyPay = pay): Promise<string[]> {
  const asked: string[] = [];
  const json = (body: string) => ({ contentType: 'application/json', body });
  await page.route('**/api/studies/1', (r) => r.fulfill(json(recorded('study'))));
  await page.route(/\/api\/studies\/1\/pay/, (r) => {
    const goal = new URL(r.request().url()).searchParams.get('goal');
    asked.push(goal ?? '');
    return r.fulfill(json(JSON.stringify(goal ? { ...answer, goal: Number(goal) } : answer)));
  });
  return asked;
}

test('what each amount of money could pay, and another goal', async ({ page, request }) => {
  const asked = await answers(page);
  await open(page, '/simulations/many/1');
  const table = page.getByRole('table', { name: 'Funds that could pay you' });
  await expect(table.getByRole('row')).toHaveCount(pay.rows.length + 2);
  await expect(table.getByRole('columnheader').nth(1)).toHaveText('Hosting');
  await expect(page.getByTestId('pay-answer')).toContainText('your full pay needs');
  const keys = ((await (await request.get('/api/glossary')).json()) as GlossaryEntry[]).map((x) => x.key);
  expect(keys).toContain(await table.getByRole('columnheader').nth(1).getAttribute('data-glossary'));

  const goal = page.getByLabel('Pay you want a year, after tax (AUD)');
  const message = page.getByText('Enter 1,000 to 10,000,000');
  await expect(goal).toHaveValue('100000');
  await goal.fill('5');
  await page.getByRole('button', { name: 'Show' }).click();
  await expect(message).toBeVisible();
  await goal.fill('60000');
  await page.getByRole('button', { name: 'Show' }).click();
  await expect.poll(() => asked).toEqual(['', '60000']);
  await expect(message).toBeHidden();
});

test('says so when no amount of money is enough', async ({ page }) => {
  await answers(page, { ...pay, yearly_gain: -0.02, steps: pay.steps.map((s) => ({ ...s, needed: null })) });
  await open(page, '/simulations/many/1');
  await expect(page.getByTestId('pay-answer')).toContainText('Not yet, however much you invest');
});

test('a simulation from before this was kept leaves it out', async ({ page }) => {
  const asked = await answers(page, { ...pay, funds: 0, steps: [], rows: [], yearly_gain: null });
  await open(page, '/simulations/many/1');
  await expect.poll(() => asked.length).toBe(1);
  await expect(page.getByRole('heading', { name: 'Can the fund pay you?' })).toBeHidden();
});

test('screenshots', async ({ page }) => {
  await answers(page);
  await open(page, '/simulations/many/1');
  const panel = page.locator('section.pay');
  await expect(panel).toBeVisible();
  await expect(panel).toHaveScreenshot('study-pay.png');
  await page.setViewportSize({ width: 390, height: 844 });
  await expectNoOverflow(page);
  await expect(panel).toHaveScreenshot('study-pay-390.png');
});
