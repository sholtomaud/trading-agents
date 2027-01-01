import { test, expect, type Page } from '@playwright/test';
import type { SettingsState } from '../../contract/types.ts';
import { expectNoOverflow, open } from './page-helpers.ts';
import { SETTINGS_URL } from './servers.ts';

// Settings ('/ceo/settings', issue #40): the owner's settings as forms. The golden server is only read
// here, so its screenshots stay stable; saving runs on a server of its own (settings.ini).

const mask = (page: Page) => [page.locator('price-ticker'), page.locator('world-clock')];
const form = (page: Page, name: string) => page.getByRole('form', { name, exact: true });

test.describe('loaded (golden fixtures)', () => {
  test('one form per group, reached from the CEO pages', async ({ page }) => {
    await open(page, '/details');
    await page.locator('ceo-page .ceo-links').getByRole('link', { name: 'Settings' }).click();
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Settings');
    for (const name of ['Costs', 'Risk limits', 'Runway and alerts', 'Assistant', 'Lab']) await expect(form(page, name)).toBeVisible();
    await expect(page.getByRole('navigation').getByRole('link', { name: 'Settings' })).toHaveAttribute('aria-current', 'page');
    await expect(page.locator('main')).not.toContainText('.ini');
  });

  test('the runway tile links to the costs form, which starts from suggested amounts', async ({ page }) => {
    await open(page, '/details');
    await page.locator('[data-key="runway"] .detail').getByRole('link', { name: 'Settings' }).click();
    const costs = form(page, 'Costs');
    await expect(costs.getByLabel('Hosting', { exact: true })).toBeFocused();
    await expect(costs.getByLabel('Hosting', { exact: true })).toHaveValue('25');
    await expect(costs.getByTestId('saved')).toContainText('Nothing is charged until you save');
    await expect(form(page, 'Risk limits').getByLabel('Maximum leverage')).toHaveValue('3');
  });

  test('a wrong amount is flagged before anything is sent', async ({ page }) => {
    let posted = 0;
    page.on('request', (r) => {
      if (r.method() === 'POST' && r.url().includes('/api/settings')) posted += 1;
    });
    await open(page, '/ceo/settings');
    const costs = form(page, 'Costs');
    await costs.getByLabel('Hosting', { exact: true }).fill('-5');
    await costs.getByRole('button', { name: 'Save costs' }).click();
    await expect(costs.getByLabel('Hosting', { exact: true })).toHaveAttribute('aria-invalid', 'true');
    await expect(costs).toContainText('Enter 0 or more.');
    expect(posted).toBe(0);
  });

  test('screenshot at 1280 × 800', async ({ page }) => {
    await open(page, '/ceo/settings');
    await expect(form(page, 'Costs')).toBeVisible();
    await expect(page).toHaveScreenshot('settings.png', { fullPage: true, mask: mask(page) });
  });

  test('fits a 390 px phone without sideways scrolling', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, '/ceo/settings');
    await expect(form(page, 'Costs')).toBeVisible();
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('settings-390.png', { fullPage: true, mask: mask(page) });
  });
});

test.describe('saving (a server of its own)', () => {
  test.use({ baseURL: SETTINGS_URL });

  test('a save is kept, shows on the treasury and survives a reload', async ({ page, request }) => {
    await open(page, '/ceo/settings');
    const costs = form(page, 'Costs');
    await costs.getByLabel('Hosting', { exact: true }).fill('31');
    await costs.getByLabel('Your salary').fill('100');
    await costs.getByRole('button', { name: 'Save costs' }).click();
    await expect(costs.getByRole('status')).toHaveText('Costs saved.');
    await expect(costs.getByTestId('saved')).toContainText('Saved 20');
    const s = (await (await request.get('/api/settings')).json()) as SettingsState;
    expect(s.groups[0].fields.find((f) => f.key === 'hosting_monthly')!.value).toBe(31);
    await page.reload();
    await expect(form(page, 'Costs').getByLabel('Hosting', { exact: true })).toHaveValue('31');
    await page.locator('settings-page .ceo-links').getByRole('link', { name: 'Treasury' }).click();
    await expect(page.getByRole('table', { name: 'Cost lines' })).toContainText('$31');
  });

  test("the server's reason for refusing is shown, and suggested values fill the form", async ({ page }) => {
    await open(page, '/ceo/settings');
    const alerts = form(page, 'Runway and alerts');
    await alerts.getByLabel('Runway warning').fill('2');
    await alerts.getByLabel('Runway critical').fill('3');
    await alerts.getByRole('button', { name: 'Save runway and alerts' }).click();
    await expect(alerts.getByRole('status')).toHaveText('Runway critical (3) may not be above Runway warning (2)');
    await alerts.getByRole('button', { name: 'Fill in suggested values' }).click();
    await expect(alerts.getByLabel('Runway warning')).toHaveValue('6');
    await alerts.getByRole('button', { name: 'Save runway and alerts' }).click();
    await expect(alerts.getByRole('status')).toHaveText('Runway and alerts saved.');
  });

  test('turning the lab on says it needs a restart', async ({ page }) => {
    await open(page, '/ceo/settings?form=lab');
    const lab = form(page, 'Lab');
    await lab.getByLabel('Lab on').check();
    await lab.getByRole('button', { name: 'Save lab' }).click();
    await expect(lab.getByText('Restart to finish.')).toBeVisible();
    await lab.getByLabel('Lab on').uncheck();
    await lab.getByRole('button', { name: 'Save lab' }).click();
    await expect(lab.getByText('Restart to finish.')).toBeHidden();
  });
});
