import { test, expect } from '@playwright/test';
import { open } from './page-helpers.ts';

// The event log covers the fund (issue #10): its kind filter offers what the floors, traders, lab
// and CEO decide, not only the seed trials, and the page says when to expect entries.

test('the kind filter groups every kind by who decided it, and the page explains the daily cadence', async ({ page }) => {
  await open(page, '/events');
  const kind = page.getByRole('combobox', { name: 'Kind' });
  const groups = await kind.locator('optgroup').evaluateAll((gs) => gs.map((g) => g.getAttribute('label')));
  expect(groups).toEqual(['Fund and floors', 'CEO: alerts, directives and risk', 'Seed trials']);
  for (const label of ['Strategy joined', 'Rebalanced', 'Gate tuned', 'Alert raised', 'Directive breach', 'Day closed']) {
    await expect(kind.getByRole('option', { name: label, exact: true })).toBeAttached();
  }
  await kind.selectOption({ label: 'Rebalanced' });
  await expect(page.getByTestId('cadence')).toContainText('once Binance publishes');
});
