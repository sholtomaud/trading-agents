import { randomUUID } from 'node:crypto';
import { test, expect, type Page } from '@playwright/test';
import type { DirectiveState } from '../../contract/types.ts';
import { expectNoOverflow, freeze, open } from './page-helpers.ts';
import { EMPTY_URL } from './servers.ts';

// Directives ('/ceo/directives'). The golden server is only read here, so its screenshots stay
// stable. Issuing and revoking run on the empty server, with a unique reason per run, so the test
// passes whatever earlier runs (or a reused server) left behind.

const mask = (page: Page) => [page.locator('price-ticker'), page.locator('world-clock')];
const form = (page: Page) => page.getByRole('form', { name: 'Issue a directive' });

const STATE: DirectiveState = {
  directives: [
    { id: 1, type: 'solvency', scope_kind: 'fund', scope_id: null, params: { reserve_months: 6 }, reason: 'The bills come first', expires_at: null, issued_at: '2026-12-10T09:00:00Z', revoked_at: null, active: true, enforced: true, summary: 'Keep 6 months of costs liquid' },
    { id: 2, type: 'note', scope_kind: 'floor', scope_id: 'directional', params: { text: 'Be careful' }, reason: 'Volatile week', expires_at: null, issued_at: '2026-12-12T09:00:00Z', revoked_at: '2026-12-13T09:00:00Z', active: false, enforced: false, summary: 'Note: Be careful' },
    { id: 3, type: 'max_drawdown', scope_kind: 'fund', scope_id: null, params: { value: 0.2 }, reason: 'Tighter limit', expires_at: '2027-03-01T00:00:00Z', issued_at: '2026-12-14T09:00:00Z', revoked_at: null, active: true, enforced: true, summary: 'Max drawdown 20%' },
  ],
  breaches: [
    { id: 1, directive_id: 1, ts: '2026-12-15T00:00:00Z', message: 'Liquid capital below the reserve', cleared_at: null },
  ],
};

test.describe('loaded (golden fixtures)', () => {
  test.beforeEach(async ({ page }) => {
    await open(page, '/ceo/directives');
    await expect(form(page)).toBeVisible();
  });

  test('heading, the rule about timing, and the list or its empty state', async ({ page, request }) => {
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Directives');
    await expect(page.getByText('applies from the next decision point').first()).toBeVisible();
    await expect(page.getByText('never changes past results').first()).toBeVisible();
    const s = (await (await request.get('/api/directives')).json()) as DirectiveState;
    const table = page.getByRole('table', { name: 'Directives' });
    if (s.directives.length) await expect(table.locator('tbody tr')).toHaveCount(s.directives.length);
    else await expect(table).toContainText('No directives yet.');
  });

  test('the form shows the parameters of the chosen type', async ({ page }) => {
    const f = form(page);
    await f.getByLabel('Type', { exact: true }).selectOption('solvency');
    await expect(f.getByLabel('Reserve (months of costs)')).toBeVisible();
    await f.getByLabel('Type', { exact: true }).selectOption('long_hold');
    await expect(f.getByLabel('Minimum chance of a gain (0 to 1)')).toBeVisible();
    await expect(f.getByLabel('Horizon (days)')).toBeVisible();
    await expect(f.getByLabel('Strategy id (optional)')).toHaveCount(0);
    await expect(f.getByLabel('Reserve (months of costs)')).toHaveCount(0);
    await f.getByLabel('Type', { exact: true }).selectOption('symbol_ban');
    await expect(f.getByLabel('Symbols')).toBeVisible();
    await f.getByLabel('Scope', { exact: true }).selectOption('floor');
    await expect(f.getByLabel('Scope id')).toBeVisible();
  });

  test('missing fields are flagged before anything is sent', async ({ page }) => {
    let posted = 0;
    page.on('request', (r) => {
      if (r.method() === 'POST' && r.url().includes('/api/directives')) posted += 1;
    });
    const f = form(page);
    await f.getByLabel('Type', { exact: true }).selectOption('solvency');
    await f.getByRole('button', { name: 'Issue directive' }).click();
    await expect(page.getByTestId('form-message')).toHaveText('Check the highlighted fields.');
    await expect(f.getByLabel('Reserve (months of costs)')).toHaveAttribute('aria-invalid', 'true');
    await expect(f.getByLabel('Reason, in your own words (required)')).toHaveAttribute('aria-invalid', 'true');
    await expect(f).toContainText('Give the reason in your own words.');
    expect(posted).toBe(0);
  });

  test('screenshot at 1280 × 800', async ({ page }) => {
    await expect(page).toHaveScreenshot('directives.png', { fullPage: true, mask: mask(page) });
  });

  test('fits a 390 px phone without sideways scrolling', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('directives-390.png', { fullPage: true, mask: mask(page) });
  });
});

test.describe('a fixed list', () => {
  test.beforeEach(async ({ page }) => {
    await page.route('**/api/directives', (route) =>
      route.request().method() === 'GET' ? route.fulfill({ json: STATE }) : route.fallback()
    );
    await open(page, '/ceo/directives');
    await expect(page.getByRole('table', { name: 'Directives' })).toBeVisible();
  });

  test('active first, revoked greyed, enforced against note; breaches listed', async ({ page }) => {
    const rows = page.getByRole('table', { name: 'Directives' }).locator('tbody tr');
    await expect(rows).toHaveCount(3);
    await expect(rows.nth(0)).toHaveAttribute('data-id', '3');
    await expect(rows.nth(1)).toHaveAttribute('data-id', '1');
    await expect(rows.nth(2)).toHaveAttribute('data-id', '2');
    await expect(rows.nth(2)).toHaveClass(/revoked/);
    await expect(rows.nth(2)).toContainText('Revoked 2026-12-13');
    await expect(rows.nth(2)).toContainText('Note (not enforced)');
    await expect(rows.nth(2)).toContainText('Floor: directional');
    await expect(rows.nth(0)).toContainText('Enforced');
    await expect(rows.nth(0)).toContainText('2027-03-01');
    await expect(rows.nth(2).getByRole('button')).toHaveCount(0);
    await expect(page.getByRole('list', { name: 'Breaches' })).toContainText('Directive #1: Liquid capital below the reserve');
  });

  test('revoke asks inline first, and cancel leaves it alone', async ({ page }) => {
    let revoked = 0;
    await page.route('**/api/directives/*/revoke', (route) => {
      revoked += 1;
      return route.fulfill({ json: { ...STATE.directives[0], active: false, revoked_at: '2026-12-16T09:30:00Z' } });
    });
    await page.getByRole('button', { name: 'Revoke directive #1' }).click();
    await expect(page.getByText('Revoke #1?')).toBeVisible();
    await page.getByRole('button', { name: 'Cancel' }).click();
    await expect(page.getByRole('button', { name: 'Revoke directive #1' })).toBeFocused();
    expect(revoked).toBe(0);
    await page.getByRole('button', { name: 'Revoke directive #1' }).click();
    await page.getByRole('button', { name: 'Yes, revoke' }).click();
    await expect(page.getByTestId('revoke-message')).toContainText('Directive #1 revoked.');
    expect(revoked).toBe(1);
  });

  test("the server's reason for a 422 is shown", async ({ page }) => {
    await page.route('**/api/directives', (route) =>
      route.request().method() === 'POST'
        ? route.fulfill({ status: 422, json: { detail: 'a solvency directive is already in force for the fund' } })
        : route.fallback()
    );
    const f = form(page);
    await f.getByLabel('Type', { exact: true }).selectOption('solvency');
    await f.getByLabel('Reserve (months of costs)').fill('6');
    await f.getByLabel('Reason, in your own words (required)').fill('Bills first');
    await f.getByRole('button', { name: 'Issue directive' }).click();
    await expect(page.getByTestId('form-message')).toHaveText(
      'The server refused it: a solvency directive is already in force for the fund'
    );
  });

  test('screenshot of a fixed list at 1280 × 800', async ({ page }) => {
    await expect(page).toHaveScreenshot('directives-fixed.png', { fullPage: true, mask: mask(page) });
  });
});

test.describe('issue and revoke (empty server)', () => {
  test('a note is issued, listed as active, then revoked', async ({ page }) => {
    const reason = `e2e ${randomUUID()}`;
    await freeze(page);
    await page.goto(`${EMPTY_URL}/ceo/directives`);
    const f = form(page);
    await expect(f).toBeVisible();
    await f.getByLabel('Type', { exact: true }).selectOption('note');
    await f.getByLabel('Note', { exact: true }).fill('Playwright was here');
    await f.getByLabel('Reason, in your own words (required)').fill(reason);
    await f.getByRole('button', { name: 'Issue directive' }).click();
    await expect(page.getByTestId('form-message')).toContainText(/Directive #\d+ issued/);

    const row = page.getByRole('table', { name: 'Directives' }).locator('tbody tr', { hasText: reason });
    await expect(row).toHaveCount(1);
    await expect(row).toContainText('Active');
    await expect(row).toContainText('Note (not enforced)');
    const id = await row.getAttribute('data-id');

    await row.getByRole('button', { name: `Revoke directive #${id}` }).click();
    await row.getByRole('button', { name: 'Yes, revoke' }).click();
    await expect(page.getByTestId('revoke-message')).toContainText(`Directive #${id} revoked.`);
    await expect(row).toContainText('Revoked');
    await expect(row).toHaveClass(/revoked/);
  });
});

test('a 503 says the treasury is not running yet', async ({ page }) => {
  await page.route('**/api/directives', (route) => route.fulfill({ status: 503, json: { detail: 'the treasury is not running' } }));
  await open(page, '/ceo/directives');
  await expect(page.getByTestId('pool-message').locator('strong')).toHaveText('The treasury is not running yet');
  await expect(form(page)).toBeHidden();
});
