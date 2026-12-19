import { test, expect, type Page } from '@playwright/test';
import { LAB_URL } from './servers.ts';
import { expectNoOverflow, freeze } from './page-helpers.ts';

// Rooms plan, work packages 11, 12 and 15 (first part): the lab's Trainees pages. The lab server
// (lab.ini) ran two rooms of 30 velez_gate agents for six generations on the recorded BTCUSDT
// market before it started, then queued their next generation; it trains nothing while the tests
// run. Every number is a backtest on fixture data, not evidence of anything.

test.use({ baseURL: LAB_URL });

async function open(page: Page, path: string) {
  await freeze(page);
  await page.goto(path);
  await expect(page.getByTestId('connection')).toHaveText('Live');
}

const table = (page: Page) => page.getByRole('table', { name: 'Trainee agents' });

test.describe('trainees (lab from fixtures)', () => {
  test('rooms and the table of trainees, filtered and paged', async ({ page }) => {
    await open(page, '/trainees');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Trainees');
    await expect(page.getByRole('link', { name: 'Trainees' })).toHaveAttribute('aria-current', 'page');
    await expect(page.getByTestId('backtest-note')).toContainText('backtest (train/validation/test)');
    await expect(page.getByTestId('backtest-note')).toContainText('not a ranking');
    await expect(page.getByTestId('lab-status')).toContainText('Not training: [compute] is off');
    await expect(page.getByTestId('lab-status')).toContainText('test 2026-10-01 to 2026-11-30');

    const room1 = page.getByRole('article', { name: 'Room 1' });
    await expect(room1).toContainText('Directional floor');
    await expect(room1).toContainText('velez_gate genome on BTCUSDT');
    await expect(room1.getByRole('definition').first()).toHaveText('30');
    await expect(page.getByRole('article')).toHaveCount(2);

    await expect(page.getByTestId('page-info')).toHaveText('1–50 of 60');
    await expect(table(page).getByRole('row')).toHaveCount(51);
    await expect(table(page).getByRole('row', { name: 'r1-0001' }).getByTestId('state')).toHaveText('Searching');
    await expect(table(page).getByRole('row', { name: 'r1-0002' }).getByTestId('test')).toHaveText(
      /^failed · Sharpe −\d+\.\d\d$/
    );
    await expect(table(page).getByRole('row', { name: 'r1-0001' }).getByTestId('test')).toHaveText('not tested');

    await page.getByRole('button', { name: 'Next' }).click();
    await expect(page.getByTestId('page-info')).toHaveText('51–60 of 60');
    await expect(page.getByRole('button', { name: 'Next' })).toBeDisabled();

    await page.getByRole('combobox', { name: 'Room', exact: true }).selectOption('room-2');
    await expect(page.getByTestId('page-info')).toHaveText('1–30 of 30');
    await expect(table(page).getByRole('row', { name: /^r1-/ })).toHaveCount(0);

    await page.getByRole('combobox', { name: 'Sort by', exact: true }).selectOption('id');
    await expect(table(page).getByRole('row').nth(1)).toHaveAccessibleName('r2-0001');

    await page.getByRole('combobox', { name: 'State', exact: true }).selectOption('graduated');
    await expect(page.getByText('No trainees match these filters.')).toBeVisible();
  });

  test('screenshot at 1280 px', async ({ page }) => {
    await open(page, '/trainees');
    await expect(page.getByTestId('page-info')).toHaveText('1–50 of 60');
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('trainees.png', { fullPage: true });
  });

  test('screenshot at 390 px', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, '/trainees');
    await expect(page.getByTestId('page-info')).toHaveText('1–50 of 60');
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('trainees-390.png');
  });

  test('a row opens the agent training view', async ({ page }) => {
    await open(page, '/trainees');
    await table(page).getByRole('link', { name: 'r1-0001' }).click();
    await expect(page).toHaveURL(/\/trainees\/r1-0001$/);
    await expect(page.getByRole('heading', { level: 1 })).toContainText('r1-0001');
    await expect(page.getByRole('link', { name: 'Trainees' }).first()).toHaveAttribute('aria-current', 'page');
  });
});

test.describe('trainee training view (lab from fixtures)', () => {
  test('a searching agent that has not reached the test window', async ({ page }) => {
    await open(page, '/trainees/r1-0001');
    await expect(page.getByTestId('state')).toHaveText('Searching');
    await expect(page.getByTestId('subtitle')).toHaveText('velez_gate genome · Room 1 · Directional floor · BTCUSDT');
    await expect(page.getByRole('img', { name: 'Training curve, generations 1 to 6' })).toBeVisible();
    await expect(page.getByRole('region', { name: 'Test window and gate' })).toContainText('Not on the test window yet');
    await expect(page.getByTestId('trading-none')).toContainText('Only a graduate trades');
    await expect(page.getByRole('table', { name: 'Best candidates' }).getByRole('row')).not.toHaveCount(1);
    await expect(page.getByRole('table', { name: 'Recent trials' }).getByRole('row')).toHaveCount(21);
    await expect(page.getByRole('meter', { name: 'Holding time' })).toBeVisible();
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('trainee-searching.png', { fullPage: true });
  });

  test('an agent whose candidate failed the gate', async ({ page }) => {
    await open(page, '/trainees/r1-0002');
    const gate = page.getByRole('region', { name: 'Test window and gate' });
    await expect(gate.getByTestId('verdict')).toHaveText('Failed the gate');
    const rules = gate.getByRole('list', { name: 'Gate rules' }).getByRole('listitem');
    await expect(rules).toHaveCount(3);
    await expect(rules.first()).toContainText(/Test Sharpe −\d+\.\d\d < 1\.00/);
    await expect(gate.getByTestId('deflated')).toContainText(/with N = [\d,]+ trials in the room/);
    await expect(gate).toContainText('Test window 2026-10-01 to 2026-11-30');
    await expect(page.getByRole('table', { name: 'Best candidates' })).toContainText('scored');
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('trainee-failed.png', { fullPage: true });
  });

  test('the failed agent at 390 px', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, '/trainees/r1-0002');
    await expect(page.getByTestId('verdict')).toHaveText('Failed the gate');
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('trainee-failed-390.png', { fullPage: true });
  });

  test('an unknown agent', async ({ page }) => {
    await open(page, '/trainees/nobody');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Trainee not found');
  });
});
