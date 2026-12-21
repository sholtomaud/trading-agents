import { test, expect, type Page } from '@playwright/test';
import { EMPTY_URL } from './servers.ts';
import { expectNoOverflow, open } from './page-helpers.ts';

const kpi = (page: Page, label: string) =>
  page.getByRole('region', { name: 'Summary' }).getByRole('group', { name: label });
const trial = (page: Page, name: string) => page.getByRole('article', { name });
const stat = (page: Page, trialName: string, label: string) =>
  trial(page, trialName).getByRole('group', { name: label });

test.describe('risk (golden fixtures)', () => {
  test.beforeEach(async ({ page }) => {
    await open(page, '/risk');
  });

  test('overall figures across the trials', async ({ page }) => {
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Seed trials: risk');
    await expect(page.getByTestId('subtitle')).toHaveText(
      'From the daily marks and open positions · marked to the close of 2026-12-15'
    );
    await expect(kpi(page, 'Deepest drawdown')).toContainText('12.57%');
    await expect(kpi(page, 'Deepest drawdown')).toContainText('velez-agent hourly 5x');
    await expect(kpi(page, 'Open notional')).toContainText('$10,000');
    await expect(kpi(page, 'Open notional')).toContainText('0.35× of $28,933 equity');
    await expect(kpi(page, 'Fees paid')).toContainText('$164.74');
    await expect(kpi(page, 'Fees paid')).toContainText('0.55% of $30,000 capital');
    await expect(kpi(page, 'Funding')).toContainText('1 estimated');
    await expect(kpi(page, 'Funding')).toContainText('funding carry BTC+ETH');
  });

  test('per trial: drawdown, worst day, exposure, fees and funding', async ({ page }) => {
    await expect(page.getByRole('article')).toHaveCount(3);
    const hourly = 'velez-agent hourly 5x';
    await expect(stat(page, hourly, 'Current drawdown')).toContainText('12.57%');
    await expect(stat(page, hourly, 'Max drawdown')).toContainText('12.57%');
    await expect(stat(page, hourly, 'Worst day')).toContainText('−6.95% on Dec 10');
    await expect(stat(page, hourly, 'Worst day')).toContainText('of 13 daily returns');
    await expect(stat(page, hourly, '1-day VaR (95%)')).toContainText('needs 20 daily returns, has 13');
    await expect(stat(page, hourly, 'Open notional')).toContainText('$0');
    await expect(stat(page, hourly, 'Open notional')).toContainText('0.00× equity');
    await expect(stat(page, hourly, 'Fees paid')).toContainText('$126.74');
    await expect(stat(page, hourly, 'Fees paid')).toContainText('1.27% of capital');
    await expect(stat(page, hourly, 'Funding')).toHaveCount(0);
    await expect(
      trial(page, hourly).getByRole('img', { name: /^Drawdown of velez-agent hourly 5x/ }).locator('path.area')
    ).toHaveCount(1);

    const carry = 'funding carry BTC+ETH';
    await expect(stat(page, carry, 'Open notional')).toContainText('$10,000');
    await expect(stat(page, carry, 'Open notional')).toContainText('1.00× equity');
    await expect(stat(page, carry, 'Funding')).toContainText('estimated');
    await expect(trial(page, carry).getByRole('meter', { name: 'Notional against equity' })).toHaveAttribute(
      'aria-valuetext',
      '1.00×'
    );
  });

  test('accessibility tree of the summary', async ({ page }) => {
    await expect(page.getByRole('region', { name: 'Summary' })).toMatchAriaSnapshot(`
      - region "Summary":
        - group "Deepest drawdown":
          - text: Deepest drawdown 12.57% velez-agent hourly 5x
        - group "Open notional":
          - text: Open notional $10,000 0.35× of $28,933 equity
        - group "Fees paid":
          - text: Fees paid $164.74 0.55% of $30,000 capital
        - group "Funding":
          - text: Funding 1 estimated funding carry BTC+ETH
    `);
  });

  test('screenshot at 1280 and at 390 without sideways scrolling', async ({ page }) => {
    await expect(page).toHaveScreenshot('risk.png', { fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('risk-390.png', { fullPage: true });
  });
});

test.describe('risk waiting for the first day (no run files)', () => {
  test.use({ baseURL: EMPTY_URL });

  test('no figures before the first complete day', async ({ page }) => {
    await open(page, '/risk');
    await expect(kpi(page, 'Deepest drawdown')).toContainText('no completed day yet');
    await expect(page.getByText('Waiting for the first full day')).toHaveCount(3);
    await expect(page.getByRole('img', { name: /^Drawdown/ })).toHaveCount(0);
  });
});
