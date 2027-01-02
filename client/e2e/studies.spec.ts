import fs from 'node:fs';
import { test, expect, type Page } from '@playwright/test';
import type { GlossaryEntry, StudyDetail } from '../../contract/types.ts';
import { isPlainLabel } from '../src/services/glossary-labels.ts';
import { STUDIES_URL } from './servers.ts';
import { expectNoOverflow, open } from './page-helpers.ts';

// Agents trained once, then many simulated funds (docs/simulations.md). One test runs them on the server; the others
// use a recorded answer (e2e/studies/*.json: a small made-up market), so their numbers and screenshots never change.

test.use({ baseURL: STUDIES_URL });

const recorded = (name: string) => fs.readFileSync(`${import.meta.dirname}/studies/${name}.json`, 'utf8');
const study = JSON.parse(recorded('study')) as StudyDetail;
const count = (n: number) => n.toLocaleString('en-US');

async function answers(page: Page) {
  const json = (body: string) => ({ contentType: 'application/json', body });
  await page.route('**/api/studies', (r) => r.fulfill(json(recorded('list'))));
  await page.route('**/api/studies/1', (r) => r.fulfill(json(recorded('study'))));
  await page.route('**/api/studies/1/agents', (r) => r.fulfill(json(recorded('agents'))));
  await page.route('**/api/studies/1/funds/*', (r) => r.fulfill(json(recorded('fund'))));
}

test('train the agents and simulate funds on the server, then replay one', async ({ page, request }) => {
  test.setTimeout(120_000);
  await page.goto('/simulations');
  await page.getByLabel('Simulated funds').selectOption('1,000');
  await page.getByRole('button', { name: 'Train and simulate' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('1,000 simulated funds');
  await page.getByRole('button', { name: 'Stop' }).click();
  await expect(page.getByTestId('status')).toContainText(/^Stopped (after|before)/);

  const made = await request.post('/api/studies', { data: { funds: 3, days: 30 } });
  expect(made.ok()).toBe(true);
  await page.goto(`/simulations/many/${(await made.json()).id}`);
  await expect(page.getByTestId('status')).toHaveText('All 3 funds simulated.', { timeout: 100_000 });
  await expect(page.getByTestId('training')).toContainText('6 agents trained on real prices');
  await page.getByLabel('or number').fill('2');
  await page.getByRole('button', { name: 'Replay' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Replay of fund 2');
  await expect(page.getByRole('group', { name: 'Money left', exact: true }).locator('.value')).toHaveText('$20,000');
});

test.describe('recorded', () => {
  test.beforeEach(async ({ page }) => answers(page));

  test('profit, loss and spend: each floor, each agent, each cost', async ({ page }) => {
    await open(page, '/simulations/many/1');
    const table = page.getByRole('table', { name: 'Profit, loss and spend' });
    const agents = study.floors.flatMap((f) => f.agents).filter((a) => a.agent);
    expect(agents.length).toBeGreaterThan(0);
    for (const a of agents) await expect(table).toContainText(`Agent ${a.agent}`);
    for (const f of study.floors) await expect(table).toContainText(`${f.name} floor`);
    for (const x of study.spend) await expect(table).toContainText(x.label);
    await expect(table.getByRole('row').last()).toContainText('Left at the end');
    await expect(page.getByTestId('safety')).toContainText('funds stayed open to the end');
    await expect(page.getByTestId('note')).toContainText('not a result of the fund');
  });

  test('every agent is one click away, the ones that passed first', async ({ page }) => {
    await open(page, '/simulations/many/1');
    await page.getByText('See every agent').click();
    const rows = page.getByRole('table', { name: 'Every agent' }).getByRole('row');
    await expect(rows).toHaveCount((JSON.parse(recorded('agents')) as unknown[]).length + 1);
    await expect(rows.nth(1)).toContainText('Passed, trades in the funds');
  });

  test('a fund number out of range is refused in words, a pick opens its replay', async ({ page }) => {
    await open(page, '/simulations/many/1');
    await page.getByLabel('or number').fill('999999');
    await page.getByRole('button', { name: 'Replay' }).click();
    await expect(page.getByText(`Enter 1 to ${count(study.plan.funds)}.`)).toBeVisible();
    await page.getByRole('link', { name: 'Typical fund' }).click();
    await expect(page).toHaveURL(new RegExp(`/simulations/many/1/${study.outcome!.picks.typical}$`));
    await expect(page.getByTestId('tiles')).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Agents training' })).toBeHidden();
    await page.getByRole('link', { name: 'All its funds' }).click();
    await expect(page).toHaveURL(/\/simulations\/many\/1$/);
  });

  test('every label has a definition', async ({ page, request }) => {
    const keys = new Set(((await (await request.get('/api/glossary')).json()) as GlossaryEntry[]).map((x) => x.key));
    await open(page, '/simulations/many/1');
    await page.getByText('See every agent').click();
    await expect(page.getByRole('table', { name: 'Every agent' })).toBeVisible();
    const labels = () => page.evaluate(() =>
      [...document.querySelectorAll<HTMLElement>('main th, main .label, main dt')].map((el) => ({ key: el.dataset.glossary ?? null, text: (el.textContent ?? '').trim() })));
    await expect.poll(async () => (await labels()).filter((l) => (l.key ? !keys.has(l.key) : !isPlainLabel(l.text)))).toEqual([]);
  });

  for (const [name, path] of [['studies', '/simulations'], ['study', '/simulations/many/1']] as const) {
    test(`screenshots: ${name}`, async ({ page }) => {
      if (name === 'studies') await page.route('**/api/sims', (r) => r.fulfill({ contentType: 'application/json', body: fs.readFileSync(`${import.meta.dirname}/sims/list.json`, 'utf8') }));
      await open(page, path);
      await expect(page.locator('main th').first()).toBeVisible();
      await expectNoOverflow(page);
      await expect(page).toHaveScreenshot(`${name}.png`, { fullPage: true });
      await page.setViewportSize({ width: 390, height: 844 });
      await expectNoOverflow(page);
      await expect(page).toHaveScreenshot(`${name}-390.png`, { fullPage: true });
    });
  }
});

test('an unknown study says so', async ({ page }) => {
  await open(page, '/simulations/many/999');
  await expect(page.getByText('No such simulation')).toBeVisible();
});
