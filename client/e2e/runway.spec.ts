import { test, expect, type Page } from '@playwright/test';
import type { RunwayForecast, RunwayHistory } from '../../contract/types.ts';
import { expectNoOverflow, open } from './page-helpers.ts';

// The runway forecast ('/ceo/runway'). Loaded tests compare the page with the golden server's
// /api/runway; the chart tests use a fixed forecast and history.

const mask = (page: Page) => [page.locator('price-ticker'), page.locator('world-clock')];

const run = (over: Partial<RunwayForecast>): RunwayForecast => ({
  run_at: '2026-12-16T02:00:00Z',
  horizon_months: 24,
  median_months: 14.2,
  p10_months: 6.5,
  p90_months: null,
  p_close_12m: 0.234,
  evidence_days: 13,
  paths: 5000,
  seed: 7,
  prior: 'Zero edge, Student-t with 4 degrees of freedom',
  band: [],
  note: 'Only 13 forward days, so the band is wide.',
  ...over,
});

const RUNWAY: RunwayHistory = {
  latest: run({
    band: Array.from({ length: 25 }, (_, m) => ({ month: m, p10: 30000 - 1800 * m, p50: 30000 - 900 * m, p90: 30000 + 200 * m })),
  }),
  history: [
    run({ run_at: '2026-12-15T02:00:00Z', median_months: 12.1, p_close_12m: 0.31 }),
    run({ run_at: '2026-12-14T02:00:00Z', median_months: null, p_close_12m: 0.12 }),
  ],
};

test.describe('loaded (golden fixtures)', () => {
  test.beforeEach(async ({ page }) => {
    await open(page, '/ceo/runway');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Runway');
  });

  test('the latest forecast, or unknown until the first run', async ({ page, request }) => {
    const r = (await (await request.get('/api/runway')).json()) as RunwayHistory;
    if (r.latest) {
      await expect(page.getByRole('group', { name: 'Median runway' })).toBeVisible();
      await expect(page.getByRole('group', { name: 'Chance of closing within 12 months' })).toBeVisible();
      await expect(page.getByTestId('note')).toHaveText(r.latest.note);
      await expect(page.getByRole('region', { name: 'Why the band is this wide' })).toContainText(r.latest.prior);
    } else {
      await expect(page.getByTestId('pool-message')).toContainText('Runway unknown');
    }
    await expect(page.getByText('This forecast rests on paper income.')).toBeVisible();
  });

  test('screenshot at 1280 × 800', async ({ page }) => {
    await expect(page).toHaveScreenshot('runway.png', { fullPage: true, mask: mask(page) });
  });

  test('fits a 390 px phone without sideways scrolling', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('runway-390.png', { fullPage: true, mask: mask(page) });
  });
});

test.describe('a fixed forecast', () => {
  test.beforeEach(async ({ page }) => {
    await page.route('**/api/runway', (route) => route.fulfill({ json: RUNWAY }));
    await open(page, '/ceo/runway');
    await expect(page.getByTestId('runway-tiles')).toBeVisible();
  });

  test('median with its band, P(close), evidence, prior and the note', async ({ page }) => {
    await expect(page.getByTestId('runway-tiles')).toMatchAriaSnapshot(`
      - group "Median runway":
        - text: Median runway paper 14.2 months 6.5 months to beyond 24 months (80% band)
      - group "Chance of closing within 12 months":
        - text: Chance of closing within 12 months paper 23% share of 5,000 simulated paths
      - group "Evidence":
        - text: Evidence paper 13 days forward paper days behind the forecast
    `);
    await expect(page.getByTestId('note')).toHaveText('Only 13 forward days, so the band is wide.');
    const why = page.getByRole('region', { name: 'Why the band is this wide' });
    await expect(why).toContainText('Zero edge, Student-t with 4 degrees of freedom');
    await expect(why).toContainText('13 forward paper days, 5,000 simulated paths');
  });

  test('a fan chart of capital and the history of the forecast', async ({ page }) => {
    await expect(page.getByRole('img', { name: /Fund capital by month/ })).toBeVisible();
    await expect(page.locator('.rw-band path.band')).toHaveCount(1);
    await expect(page.locator('.rw-band path.line')).toHaveCount(3);
    await expect(page.getByRole('img', { name: /Median runway by nightly run/ })).toBeVisible();
    await expect(page.getByRole('img', { name: /Chance of closing within 12 months by nightly run/ })).toBeVisible();
    await expect(page.getByText('A median beyond the horizon is drawn at the horizon.')).toBeVisible();
  });

  test('screenshot of a fixed forecast at 1280 × 800', async ({ page }) => {
    await expect(page).toHaveScreenshot('runway-fixed.png', { fullPage: true, mask: mask(page) });
  });
});

test('no forecast yet says unknown, with why', async ({ page }) => {
  await page.route('**/api/runway', (route) => route.fulfill({ json: { latest: null, history: [] } }));
  await open(page, '/ceo/runway');
  await expect(page.getByTestId('pool-message')).toContainText('Runway unknown: no forecast has run yet');
  await expect(page.getByTestId('runway-tiles')).toBeHidden();
});

test('a 503 says the treasury is not running yet', async ({ page }) => {
  await page.route('**/api/runway', (route) => route.fulfill({ status: 503, json: { detail: 'the treasury is not running' } }));
  await open(page, '/ceo/runway');
  await expect(page.getByTestId('pool-message').locator('strong')).toHaveText('The treasury is not running yet');
});
