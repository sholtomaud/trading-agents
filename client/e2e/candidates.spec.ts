import { test, expect, type Page } from '@playwright/test';
import { LAB_URL } from './servers.ts';
import { expectNoOverflow, open } from './page-helpers.ts';

// Strategies at scale (issue #10). The golden server has no lab; the lab server ran two rooms of 30
// trainees for six generations from fixtures, so it holds hundreds of candidates and no graduate.

const candidates = (page: Page) => page.getByRole('table', { name: 'Candidates', exact: true });
const mask = (page: Page) => [page.locator('price-ticker'), page.locator('world-clock')];

test.describe('strategies without a lab (golden fixtures)', () => {
  test('the leaderboard says why it is short and where the candidates are', async ({ page }) => {
    await open(page, '/strategies');
    const views = page.getByRole('group', { name: 'Strategy views' });
    await expect(views.getByRole('link', { name: 'Leaderboard' })).toHaveAttribute('aria-current', 'page');
    await expect(views.getByRole('link', { name: 'Lab candidates' })).toHaveAttribute('href', '/strategies/candidates');
    await expect(page.getByTestId('why')).toContainText('Only candidates that pass the gate become strategies');
    await expect(page.getByTestId('why')).toContainText('has not scored any candidates yet');
    await expect(page.locator('#sp-title')).toHaveText('Leaderboard');
  });

  test('the candidates view says the lab is off', async ({ page }) => {
    await open(page, '/strategies/candidates');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Lab candidates');
    await expect(candidates(page)).toContainText('No candidates yet');
    await expect(page.getByRole('navigation').getByRole('link', { name: 'Strategies' })).toHaveAttribute('aria-current', 'page');
  });
});

test.describe('lab candidates (lab from fixtures)', () => {
  test.use({ baseURL: LAB_URL });

  test('the leaderboard links to how many candidates the lab scored', async ({ page }) => {
    await open(page, '/strategies');
    const why = page.getByTestId('why');
    await expect(why.getByRole('link', { name: /\d[\d,]* candidates/ })).toHaveAttribute('href', '/strategies/candidates');
  });

  test('a hundred at a time, labelled as backtest, each opening its configuration', async ({ page }) => {
    await open(page, '/strategies/candidates');
    await expect(page.locator('.cp-note')).toContainText('Backtest only.');
    await expect(page.locator('.cp-note')).toContainText('never a ranking');
    await expect(candidates(page).locator('tbody tr')).toHaveCount(100);
    await expect(page.getByTestId('range')).toHaveText(/^1–100 of [\d,]+ candidates$/);
    const first = candidates(page).locator('tbody tr').first();
    await expect(first.getByRole('link').nth(1)).toHaveAttribute('href', /^\/trainees\/r\d-\d{4}$/);

    await page.getByRole('link', { name: 'Next →' }).click();
    await expect(page).toHaveURL('/strategies/candidates?page=2');
    await expect(page.getByTestId('range')).toHaveText(/^101–200 of /);

    await candidates(page).locator('tbody tr').first().getByRole('link').first().click();
    await expect(page).toHaveURL(/\/strategies\/candidates\/\d+$/);
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(/^velez_gate #\d+$/);
    await expect(page.locator('.cd-banner')).toContainText('Not a strategy.');
    await expect(page.getByRole('table', { name: 'Parameters' }).getByRole('row')).not.toHaveCount(0);
    await expect(page.getByTestId('code-hash')).not.toBeEmpty();
    await expect(page.getByRole('table', { name: 'Evaluations' })).toContainText('train');
    await expect(page.locator('.cd-set')).toContainText('2026-10-01 to 2026-12-01');
    await expect(page.locator('.cd-set')).toContainText('≥ 30 trades, beats buy-and-hold');
  });

  test('filters live in the URL', async ({ page }) => {
    await open(page, '/strategies/candidates');
    await page.getByRole('combobox', { name: 'Show' }).selectOption('tested');
    await expect(page).toHaveURL('/strategies/candidates?show=tested');
    const rows = candidates(page).locator('tbody tr');
    await expect(rows.first()).toContainText('failed the gate');
    await page.getByRole('combobox', { name: 'Room' }).selectOption('room-2');
    await expect(page).toHaveURL('/strategies/candidates?room=room-2&show=tested');
    await expect(rows.first()).toContainText('room-2');
    await expect(candidates(page).locator('tbody tr', { hasNotText: 'room-2' })).toHaveCount(0);
  });

  test('a candidate that reached the gate shows its verdict', async ({ page }) => {
    await open(page, '/strategies/candidates?show=tested');
    await candidates(page).locator('tbody tr').first().getByRole('link').first().click();
    await expect(page.locator('.cd-gate')).toContainText('Failed on');
    await expect(page.locator('.cd-gate li').first()).toBeVisible();
  });

  test('an unknown candidate', async ({ page }) => {
    await open(page, '/strategies/candidates/999999');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Candidate not found');
  });

  test('screenshots at 1280 and fits 390', async ({ page }) => {
    await open(page, '/strategies/candidates');
    await expect(candidates(page).locator('tbody tr')).toHaveCount(100);
    await expect(page).toHaveScreenshot('candidates.png', { mask: mask(page) });
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
    await page.setViewportSize({ width: 1280, height: 800 });
    await candidates(page).locator('tbody tr').first().getByRole('link').first().click();
    await expect(page.getByRole('table', { name: 'Parameters' })).toBeVisible();
    await page.mouse.move(0, 0); // no definition bubble in the picture
    await expect(page).toHaveScreenshot('candidate.png', { fullPage: true, mask: mask(page) });
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
  });
});
