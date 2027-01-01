import fs from 'node:fs';
import { test, expect, type Page } from '@playwright/test';
import type { GlossaryEntry, SimReplay } from '../../contract/types.ts';
import { isPlainLabel } from '../src/services/glossary-labels.ts';
import { SIMS_URL } from './servers.ts';
import { expectNoOverflow, open } from './page-helpers.ts';

// Simulations (docs/simulations.md). One test runs real simulated funds on the server and replays one. The others use
// a recorded answer (e2e/sims/*.json: a small made-up market), so their numbers and screenshots never change.

test.use({ baseURL: SIMS_URL });

const recorded = (name: string) => fs.readFileSync(`${import.meta.dirname}/sims/${name}.json`, 'utf8');
const replay = JSON.parse(recorded('replay')) as SimReplay;

async function answers(page: Page) {
  const json = (body: string) => ({ contentType: 'application/json', body });
  await page.route('**/api/sims', (r) => r.fulfill(json(recorded('list'))));
  await page.route('**/api/studies', (r) => r.fulfill(json('{"enabled":true,"busy":false,"funds":5000,"max_funds":20000,"costs":null,"start_capital":20000,"trained_at":null,"studies":[]}')));
  await page.route('**/api/sims/1', (r) => r.fulfill(json(recorded('batch'))));
  await page.route('**/api/sims/1/runs/*', (r) => r.fulfill(json(recorded('replay'))));
}

const slider = (page: Page) => page.getByRole('slider', { name: 'Moment of the run' });
const tile = (page: Page, name: string) => page.getByRole('group', { name, exact: true }).locator('.value');

test('run simulated funds on the server, watch them finish and replay one', async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto('/trainees');
  await page.getByRole('link', { name: /Simulate the whole fund/ }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Simulations');
  await expect(page.getByTestId('costs')).toContainText('$5,050 a month in costs, $5,000 of it your salary');
  await page.getByText('Watch agents train inside each fund').click();
  await page.getByLabel('How many funds').fill('0');
  await page.getByRole('button', { name: 'Run simulations' }).click();
  await expect(page.getByText('How many funds: enter 1 to 200.')).toBeVisible();
  await page.getByLabel('How many funds').fill('2');
  await page.getByLabel('How long each trades').selectOption('3 months');
  await page.getByLabel('Agents per room').fill('1');
  await page.getByRole('button', { name: 'Run simulations' }).click();

  await expect(page.getByRole('heading', { level: 1 })).toHaveText(/^Simulation \d+$/);
  await expect(page.getByTestId('status')).toHaveText('All 2 runs finished.', { timeout: 100_000 });
  await expect(page.getByTestId('safety')).toContainText(/^(All 2|[01] of 2) funds stayed open to the end/);   // the markets are random
  await page.getByRole('table', { name: 'Every run' }).getByRole('link', { name: 'Run 1' }).click();
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Replay of run 1');
  await expect(tile(page, 'Money left')).toHaveText('$20,000');
  await slider(page).fill((await slider(page).getAttribute('max'))!);
  await expect(page.getByTestId('ending')).toContainText(/The fund (closed|was still open)/);
});

test.describe('recorded simulations', () => {
  test.beforeEach(async ({ page }) => answers(page));

  test('a batch shows the spread beside the best run, and leads to a replay', async ({ page }) => {
    await open(page, '/simulations/1');
    const o = JSON.parse(recorded('batch')).outcome;
    await expect(page.getByTestId('safety')).toContainText(`${o.survived} of ${o.runs} funds stayed open`);
    for (const name of ['Typical ending', 'Worst ending', 'Best ending']) await expect(tile(page, name)).toBeVisible();
    await expect(page.getByTestId('note')).toContainText('not a result of the fund');
    await expect(page.getByRole('table', { name: 'Every run' }).getByRole('row')).toHaveCount(o.runs + 1);
    await page.getByRole('link', { name: /^Worst run/ }).click();
    await expect(page).toHaveURL(new RegExp(`/simulations/1/${o.picks.worst}$`));
  });

  test('the replay plays at the chosen speed, pauses and starts again', async ({ page }) => {
    await open(page, '/simulations/1/1');
    const clock = page.getByTestId('clock');
    await expect(clock).toContainText('Day 1 of 70');
    // At 100,000x a simulated day takes 0.864 s; at 100x, 14 minutes.
    await page.getByRole('button', { name: 'Play' }).click();
    await page.clock.runFor(9_000);
    await expect(clock).toContainText('Day 11 of 70');
    await page.getByRole('button', { name: 'Pause' }).click();
    await page.clock.runFor(9_000);
    await expect(clock).toContainText('Day 11 of 70');
    await page.getByRole('button', { name: 'Back to start' }).click();
    await page.getByLabel('Speed').selectOption('100');
    await page.getByRole('button', { name: 'Play' }).click();
    await page.clock.runFor(60_000);
    await expect(clock).toContainText('Day 1 of 70');
    await expect(clock).toContainText('01:00 UTC');
  });

  test('every moment shows the fund as it stood: money, agents, strategies, trades', async ({ page }) => {
    await open(page, '/simulations/1/1');
    const money = (v: number) => `$${Math.round(v).toLocaleString('en-US')}`;
    for (const day of [0, 20, 40]) {
      await slider(page).fill(String(day * 24));
      await expect(tile(page, 'Money left')).toHaveText(money(replay.nav[day]));
      await expect(page.getByTestId('training')).toContainText(`${replay.trials[day].toLocaleString('en-US')} strategies tried`);
    }
    const before = await page.getByTestId('clock').textContent();
    await page.getByRole('button', { name: 'Next event' }).click();
    await expect(page.getByTestId('clock')).not.toHaveText(before!);
    await slider(page).fill((await slider(page).getAttribute('max'))!);
    await expect(page.getByTestId('ending')).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Where the money went' })).toBeVisible();
    await expect(page.getByRole('table', { name: 'Strategies in the fund' })).toContainText('found by agent');
  });

  test('every label has a definition', async ({ page, request }) => {
    const keys = new Set(((await (await request.get('/api/glossary')).json()) as GlossaryEntry[]).map((x) => x.key));
    for (const path of ['/simulations', '/simulations/1', '/simulations/1/1']) {
      await page.goto(path);
      if (path.endsWith('/1/1')) await slider(page).fill(String(30 * 24));
      await expect(page.locator('main th').first()).toBeVisible();
      await page.waitForTimeout(300);
      const labels = await page.evaluate(() =>
        [...document.querySelectorAll<HTMLElement>('main th, main .label, main dt')].map((el) => ({
          key: el.dataset.glossary ?? null,
          text: (el.textContent ?? '').trim(),
        }))
      );
      expect(labels.filter((l) => (l.key ? !keys.has(l.key) : !isPlainLabel(l.text)))).toEqual([]);
    }
  });

  for (const [name, path] of [['simulations', '/simulations'], ['simulation', '/simulations/1'], ['replay', '/simulations/1/1']] as const) {
    test(`screenshots: ${name}`, async ({ page }) => {
      await open(page, path);
      const settle = async () => {
        if (name === 'replay') await slider(page).fill(String(40 * 24));
        await expect(page.locator('main th').first()).toBeVisible();
        await expectNoOverflow(page);
      };
      await settle();
      await expect(page).toHaveScreenshot(`${name}.png`, { fullPage: true });
      await page.setViewportSize({ width: 390, height: 844 });
      await settle();
      await expect(page).toHaveScreenshot(`${name}-390.png`);
    });
  }
});

test('an unknown simulation says so', async ({ page }) => {
  await open(page, '/simulations/999');
  await expect(page.getByText('No such simulation')).toBeVisible();
});
