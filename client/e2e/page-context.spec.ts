import { test, expect, type Page } from '@playwright/test';
import type { PageContext } from '../../contract/types.ts';
import { freeze, open } from './page-helpers.ts';

// Every page publishes what it shows as <script type="application/json" id="page-context">, built
// from the same data it renders (docs/ceo-plan.md, "Every page readable by an LLM"). These tests
// read it back on the golden server and check each number's text is on the screen.

async function context(page: Page): Promise<PageContext> {
  const text = await page.locator('script#page-context').textContent();
  return JSON.parse(text ?? 'null') as PageContext;
}

/** Waits until the context is for `path` and has at least `min` numbers (data has arrived). */
async function contextFor(page: Page, path: string, min = 0): Promise<PageContext> {
  await expect
    .poll(async () => {
      const c = await context(page).catch(() => null);
      return c && c.path === path && c.numbers.length >= min ? 'ready' : 'waiting';
    })
    .toBe('ready');
  return context(page);
}

const ROUTES = [
  '/',
  '/ceo',
  '/details',
  '/floors',
  '/ceo/treasury',
  '/ceo/runway',
  '/ceo/directives',
  '/floor',
  '/floors/directional',
  '/strategies',
  '/trainees',
  '/trials',
  '/risk',
  '/events',
  '/nowhere',
];

test.describe('every route', () => {
  for (const path of ROUTES) {
    test(`${path} has one page context for its path`, async ({ page }) => {
      await freeze(page);
      await page.goto(path);
      await expect(page.locator('script#page-context')).toHaveCount(1);
      await expect(page.locator('script#page-context')).toHaveAttribute('type', 'application/json');
      const c = await contextFor(page, path);
      expect(c.title.length).toBeGreaterThan(0);
      expect(c.purpose).toMatch(/\.$/);
    });
  }

  test('navigating replaces the context', async ({ page }) => {
    await open(page, '/details');
    await contextFor(page, '/details');
    await page.getByRole('navigation').getByRole('link', { name: 'Strategies' }).click();
    await contextFor(page, '/strategies');
    await expect(page.locator('script#page-context')).toHaveCount(1);
  });
});

const KEY_PAGES = ['/details', '/floors', '/ceo/treasury', '/floors/directional', '/strategies', '/trials', '/risk', '/'];

test.describe('numbers match the page', () => {
  for (const path of KEY_PAGES) {
    test(`${path}: every value_text is on the screen`, async ({ page }) => {
      await open(page, path);
      const c = await contextFor(page, path, 1);
      const shown = await page.locator('#router-outlet').innerText();
      for (const n of c.numbers) {
        expect(shown, `${n.label}: ${n.value_text}`).toContain(n.value_text);
      }
      for (const n of c.numbers) expect(['forward_paper', 'backtest', 'estimate', 'real', 'config', 'count']).toContain(n.kind);
    });
  }

  test('the treasury keeps real costs apart from paper income', async ({ page }) => {
    await open(page, '/ceo/treasury');
    const c = await contextFor(page, '/ceo/treasury', 1);
    expect(c.numbers.find((n) => n.label === 'Costs')?.kind).toBe('real');
    expect(c.numbers.find((n) => n.label === 'Trading income')?.kind).toBe('forward_paper');
  });

  test('a floor names its entities with links', async ({ page }) => {
    await open(page, '/floors/directional');
    const c = await contextFor(page, '/floors/directional', 1);
    expect(c.entities[0]).toMatchObject({ kind: 'floor', id: 'directional', link: '/floors/directional' });
    expect(c.entities.some((e) => e.kind === 'trader')).toBe(true);
  });
});
