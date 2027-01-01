import { test, expect, type Page } from '@playwright/test';
import type { GlossaryEntry } from '../../contract/types.ts';
import { LAB_URL } from './servers.ts';
import { open } from './page-helpers.ts';
import { isPlainLabel } from '../src/services/glossary-labels.ts';

// Issue #10: every indicator on every page explains itself on hover. Each page's column headers,
// tile labels and fact labels either carry a glossary key that the server defines, or are plain
// (a name, a date, a raw parameter name).

const PAGES = [
  '/', '/details', '/floors', '/ceo/treasury', '/ceo/runway', '/floors/directional', '/floors/market_neutral',
  '/strategies', '/strategies/trend_1d', '/traders/directional-top1', '/trials', '/trials/hourly_5x',
  '/floor', '/risk',
];

async function labels(page: Page) {
  // The bubble annotates labels as the page renders; give it the page's polls.
  await page.waitForTimeout(300);
  return page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('main th, main .label, main dt')].map((el) => ({
      key: el.dataset.glossary ?? null,
      text: (el.firstChild?.nodeType === 3 && el.firstChild.textContent?.trim()
        ? el.firstChild.textContent
        : el.textContent ?? '').replace(/\s+/g, ' ').trim(),
    }))
  );
}

async function check(page: Page, path: string, keys: Set<string>) {
  const found = await labels(page);
  expect(found.length, `${path} shows labels`).toBeGreaterThan(0);
  const unexplained = found.filter((l) => !l.key && !isPlainLabel(l.text)).map((l) => l.text);
  expect(unexplained, `labels on ${path} with no definition`).toEqual([]);
  const unknown = found.filter((l) => l.key && !keys.has(l.key)).map((l) => `${l.text} → ${l.key}`);
  expect(unknown, `keys on ${path} the glossary lacks`).toEqual([]);
}

test.describe('every label has a definition (golden fixtures)', () => {
  for (const path of PAGES) {
    test(path, async ({ page, request }) => {
      const keys = new Set(((await (await request.get('/api/glossary')).json()) as GlossaryEntry[]).map((e) => e.key));
      await open(page, path);
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
      await check(page, path, keys);
    });
  }

  test('a column header shows its definition on hover', async ({ page }) => {
    await open(page, '/strategies');
    const header = page.getByRole('columnheader', { name: 'Sharpe', exact: true }).first();
    await expect(header).toHaveAttribute('data-glossary', 'sharpe');
    await header.hover();
    const bubble = page.getByRole('tooltip');
    await expect(bubble).toBeVisible();
    await expect(bubble).toContainText('Sharpe ratio');
    await expect(bubble).not.toContainText('No definition');
  });
});

test.describe('every label has a definition (lab)', () => {
  test.use({ baseURL: LAB_URL });

  test('/trainees and a trainee', async ({ page, request }) => {
    const keys = new Set(((await (await request.get('/api/glossary')).json()) as GlossaryEntry[]).map((e) => e.key));
    await open(page, '/trainees');
    await expect(page.getByRole('table').first()).toBeVisible();
    await check(page, '/trainees', keys);
    await page.locator('main a[href^="/trainees/"]').first().click();
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
    await check(page, 'a trainee', keys);
    await open(page, '/strategies/candidates');
    await expect(page.getByRole('table', { name: 'Candidates', exact: true })).toBeVisible();
    await check(page, '/strategies/candidates', keys);
    await page.getByRole('table', { name: 'Candidates', exact: true }).locator('tbody tr').first().getByRole('link').first().click();
    await expect(page.getByRole('table', { name: 'Parameters' })).toBeVisible();
    await check(page, 'a candidate', keys);
  });
});
