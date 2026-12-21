import { test, expect } from '@playwright/test';
import { open } from './page-helpers.ts';

// The seed trials' pages sit under one menu tab, with their own sub-tabs (issue #10).

for (const [label, path, heading] of [
  ['Overview', '/trials', 'Seed trials'],
  ['Live positions', '/floor', 'Seed trials: live positions'],
  ['Risk', '/risk', 'Seed trials: risk'],
]) {
  test(`the ${label} sub-tab`, async ({ page }) => {
    await open(page, label === 'Overview' ? '/risk' : '/trials');
    const tabs = page.getByRole('group', { name: 'Seed trials' });
    await tabs.getByRole('link', { name: label }).click();
    await expect(page).toHaveURL(path);
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(heading);
    await expect(tabs.getByRole('link', { name: label })).toHaveAttribute('aria-current', 'page');
    await expect(page.getByRole('navigation').getByRole('link', { name: 'Seed trials' })).toHaveAttribute('aria-current', 'page');
  });
}

test('the menu no longer offers the seed trials as the trading floor', async ({ page }) => {
  await open(page, '/');
  const nav = page.getByRole('navigation');
  for (const gone of ['Trading floor', 'Trials', 'Risk']) await expect(nav.getByRole('link', { name: gone, exact: true })).toHaveCount(0);
});
