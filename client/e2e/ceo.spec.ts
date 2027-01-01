import { test, expect, type Page } from '@playwright/test';
import type { Fund, GlossaryEntry, Headline } from '../../contract/types.ts';
import { expectNoOverflow, freeze, open } from './page-helpers.ts';

// The full report ('/details'), the CEO page until the Fund page took its place. Loaded tests compare the page with what the golden server's
// /api/headline, /api/fund and /api/glossary return, so they hold whatever the treasury computes;
// the alert and unknown-value tests use a fixed headline.

/** The price tape, the clock and the as-of line change with the feed and the time. */
const mask = (page: Page) => [page.locator('price-ticker'), page.locator('world-clock'), page.getByTestId('as-of')];
const tiles = (page: Page) => page.getByTestId('indicators').getByRole('group');

const HEADLINE: Headline = {
  as_of: '2026-12-16T00:00:00Z',
  paper_note: 'Trading income is paper; costs are real.',
  indicators: [
    { key: 'runway', label: 'Runway', value: 14, value_text: '14 months (8 to 24)', detail: 'P(close within 12 months) 18%', status: 'warn', trend: 'down', better: 'up', paper: true, glossary: 'runway', link: '/ceo/runway' },
    { key: 'net_cash_flow', label: 'Net cash flow, 30 days', value: -120, value_text: '−$120', detail: 'income $40 paper − costs $160', status: 'critical', trend: 'up', better: 'up', paper: true, glossary: 'net_cash_flow', link: '/ceo/treasury' },
    { key: 'drawdown', label: 'Drawdown vs limit', value: null, value_text: '', detail: 'no complete day yet', status: 'unknown', trend: null, better: 'down', paper: true, glossary: 'drawdown', link: '/risk' },
    { key: 'return_vs_benchmark', label: 'Return vs benchmark', value: 1.2, value_text: '+1.20 pp', detail: 'Sharpe 0.8', status: 'ok', trend: 'flat', better: 'up', paper: true, glossary: 'return_vs_benchmark', link: '/' },
    { key: 'directives', label: 'Directive compliance', value: 0, value_text: '2 in force, 0 breached', detail: 'solvency first', status: 'ok', trend: null, better: 'down', paper: false, glossary: 'directives', link: '/ceo/directives' },
  ],
  alerts: [
    { id: 1, ts: '2026-12-16T03:00:00Z', level: 'warn', indicator: 'runway', message: 'Median runway under 18 months', cleared_at: null },
    { id: 2, ts: '2026-12-15T03:00:00Z', level: 'critical', indicator: 'net_cash_flow', message: 'Net cash flow negative two months running', cleared_at: null },
    { id: 3, ts: '2026-12-14T03:00:00Z', level: 'critical', indicator: 'drawdown', message: 'An old one', cleared_at: '2026-12-14T09:00:00Z' },
  ],
};

test.describe('loaded (golden fixtures)', () => {
  test.beforeEach(async ({ page }) => {
    await open(page, '/details');
    await expect(tiles(page).first()).toBeVisible();
  });

  test('heading, and the first sub-tab of Details', async ({ page }) => {
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Full report');
    const nav = page.getByRole('navigation', { name: 'Details' });
    await expect(nav.getByRole('link').first()).toHaveText('Full report');
    await expect(nav.getByRole('link', { name: 'Full report' })).toHaveAttribute('aria-current', 'page');
    await expect(nav.getByRole('link', { name: 'Compare floors' })).not.toHaveAttribute('aria-current', 'page');
  });

  test('five indicators in the API order, each with its value, status, paper badge and link', async ({ page, request }) => {
    const h = (await (await request.get('/api/headline')).json()) as Headline;
    expect(h.indicators).toHaveLength(5);
    await expect(tiles(page)).toHaveCount(5);
    for (const [i, ind] of h.indicators.entries()) {
      const tile = tiles(page).nth(i);
      await expect(tile).toHaveAttribute('data-key', ind.key);
      await expect(tile).toHaveAttribute('data-status', ind.status);
      await expect(page.getByRole('group', { name: ind.label, exact: true })).toBeVisible();
      await expect(tile.getByTestId('value')).toContainText(ind.value_text.trim() || 'unknown');
      await expect(tile.locator('.badge.paper')).toHaveCount(ind.paper ? 1 : 0);
      await expect(tile.getByRole('link', { name: /Drill down/ })).toHaveAttribute('href', ind.link);
    }
    await expect(page.getByTestId('paper-note')).toHaveText(h.paper_note);
  });

  test('one line per floor and the directives in force, with links', async ({ page, request }) => {
    const fund = (await (await request.get('/api/fund')).json()) as Fund;
    const floors = page.getByRole('region', { name: 'Floors' });
    await expect(floors.getByRole('listitem')).toHaveCount(fund.floors.length);
    for (const f of fund.floors) {
      await expect(floors.getByRole('link', { name: f.name })).toHaveAttribute('href', `/floors/${f.id}`);
    }
    const directives = page.getByRole('region', { name: 'Directives' });
    await expect(directives).toContainText('in force');
    await expect(directives.getByRole('link')).toHaveAttribute('href', '/ceo/directives');
  });

  test('a definition bubble on focus, from the glossary', async ({ page, request }) => {
    const h = (await (await request.get('/api/headline')).json()) as Headline;
    const glossary = (await (await request.get('/api/glossary')).json()) as GlossaryEntry[];
    const first = h.indicators[0];
    const entry = glossary.find((g) => g.key.toLowerCase() === first.glossary.toLowerCase());
    await tiles(page).first().locator('[data-glossary]').focus();
    const tip = page.getByRole('tooltip');
    await expect(tip).toBeVisible();
    await expect(tip).toContainText(entry ? entry.definition : 'No definition in the glossary yet.');
    await page.keyboard.press('Escape');
    await expect(tip).toBeHidden();
  });

  test('an indicator opens its page', async ({ page, request }) => {
    const h = (await (await request.get('/api/headline')).json()) as Headline;
    await tiles(page).first().getByRole('link', { name: /Drill down/ }).click();
    await expect(page).toHaveURL(h.indicators[0].link);
  });

  test('screenshot at 1280 × 800', async ({ page }) => {
    await expect(page).toHaveScreenshot('ceo.png', { fullPage: true, mask: mask(page) });
  });

  test('fits a 390 px phone without sideways scrolling', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('ceo-390.png', { fullPage: true, mask: mask(page) });
  });
});

test.describe('a fixed headline', () => {
  test.beforeEach(async ({ page }) => {
    await page.route('**/api/headline', (route) => route.fulfill({ json: HEADLINE }));
    await open(page, '/details');
    await expect(tiles(page)).toHaveCount(5);
  });

  test('a critical alert raises a banner; open alerts list critical first', async ({ page }) => {
    const banner = page.getByRole('alert');
    await expect(banner).toContainText('A critical alert is open');
    await expect(banner).toContainText('Net cash flow negative two months running');
    await expect(banner).not.toContainText('An old one');
    const items = page.getByRole('list', { name: 'Open alerts' }).getByRole('listitem');
    await expect(items).toHaveCount(2);
    await expect(items.nth(0)).toContainText('Critical');
    await expect(items.nth(1)).toContainText('Median runway under 18 months');
  });

  test('status words, trend arrows by the better direction, unknown instead of zero', async ({ page }) => {
    await expect(page.getByRole('group', { name: 'Runway' })).toContainText('Watch');
    await expect(page.getByRole('group', { name: 'Runway' }).getByRole('img', { name: 'down since the previous day (worse)' })).toBeVisible();
    await expect(page.getByRole('group', { name: 'Net cash flow, 30 days' }).getByRole('img', { name: 'up since the previous day (better)' })).toBeVisible();
    const dd = page.getByRole('group', { name: 'Drawdown vs limit' });
    await expect(dd.getByTestId('value')).toHaveText('unknown');
    await expect(dd).toContainText('no complete day yet');
    await expect(dd).toContainText('Unknown');
    await expect(page.getByRole('group', { name: 'Directive compliance' }).locator('.badge.paper')).toHaveCount(0);
  });

  test('accessibility tree of an indicator', async ({ page }) => {
    await expect(page.getByRole('group', { name: 'Runway' })).toMatchAriaSnapshot(`
      - group "Runway":
        - text: Runway Watch paper 14 months (8 to 24)
        - img "down since the previous day (worse)"
        - paragraph: P(close within 12 months) 18%
        - link "Drill down into Runway →":
          - /url: /ceo/runway
    `);
  });

  test('screenshot with alerts at 1280 × 800', async ({ page }) => {
    await expect(page).toHaveScreenshot('ceo-alerts.png', { fullPage: true, mask: mask(page) });
  });
});

test.describe('the treasury is not running', () => {
  test('a 503 says so and fills in later', async ({ page }) => {
    await page.route('**/api/headline', (route) => route.fulfill({ status: 503, json: { detail: 'the treasury is not running' } }));
    await open(page, '/details');
    const message = page.getByTestId('pool-message');
    await expect(message.locator('strong')).toHaveText('The treasury is not running yet');
    await expect(message).toContainText('fills in by itself');
    await expect(page.getByTestId('indicators')).toBeHidden();
  });

  test('no server says so', async ({ page }) => {
    await freeze(page);
    await page.route('**/api/headline', (route) => route.abort());
    await page.goto('/details');
    await expect(page.getByTestId('pool-message')).toContainText('Server unreachable');
  });
});
