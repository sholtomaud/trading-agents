import { test, expect, type Page } from '@playwright/test';
import { expectNoOverflow, NOW, open, relay, freeze } from './page-helpers.ts';

const log = (page: Page) => page.getByRole('list', { name: 'Event log' });
const rows = (page: Page) => log(page).getByRole('listitem');

test.describe('event log (golden fixtures)', () => {
  test('every event, newest first', async ({ page }) => {
    await open(page, '/events');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Events');
    await expect(rows(page)).toHaveCount(16);
    await expect(rows(page).first()).toContainText('trend 1d (BTC or cash) marked 2026-12-15 at $10,000.00.');
    await expect(rows(page).first()).toContainText('Day closed');
    await expect(rows(page).first()).toContainText('Dec 16 00:00');
    await expect(rows(page).last()).toContainText('velez-agent hourly 5x started its 90-day paper trial.');
    await expect(page.getByRole('button', { name: 'Older events' })).toHaveCount(0);
    await expect(page.getByTestId('count')).toHaveText('16 events · start of the log');
  });

  test('pages back with "Older events"', async ({ page }) => {
    await open(page, '/events?limit=6');
    await expect(rows(page)).toHaveCount(6);
    await expect(page.getByTestId('count')).toHaveText('6 events loaded');
    await page.getByRole('button', { name: 'Older events' }).click();
    await expect(rows(page)).toHaveCount(12);
    await expect(rows(page).nth(6)).toContainText('velez-agent hourly 5x opened long BTCUSDT, $15,508.20');
    await page.getByRole('button', { name: 'Older events' }).click();
    await expect(rows(page)).toHaveCount(16);
    await expect(page.getByRole('button', { name: 'Older events' })).toHaveCount(0);
    await expect(page.getByTestId('count')).toHaveText('16 events · start of the log');
  });

  test('filters by trial and by kind', async ({ page }) => {
    await open(page, '/events');
    await page.getByRole('combobox', { name: 'Trial' }).selectOption({ label: 'funding carry BTC+ETH' });
    await expect(rows(page)).toHaveCount(4);
    await page.getByRole('combobox', { name: 'Kind' }).selectOption({ label: 'Position opened' });
    await expect(rows(page)).toHaveCount(2);
    await expect(page.getByTestId('count')).toHaveText('2 of 16 events · start of the log');
    await page.getByRole('combobox', { name: 'Trial' }).selectOption({ label: 'All trials' });
    await expect(rows(page)).toHaveCount(6);
    await page.getByRole('combobox', { name: 'Kind' }).selectOption({ label: 'Halted' });
    await expect(rows(page)).toHaveCount(0);
    await expect(page.getByText('No events match')).toBeVisible();
  });

  test('live events from the stream go on top', async ({ page }) => {
    await freeze(page);
    const ws = await relay(page);
    await page.goto('/events');
    await expect(page.getByTestId('connection')).toHaveText('Live');
    await expect(rows(page)).toHaveCount(16);
    const seq = ws.nextSeq;
    expect(seq).toBeGreaterThan(16);
    ws.send('event', {
      seq,
      ts: NOW.toISOString(),
      kind: 'data_late',
      trial_id: null,
      message: 'The 2026-12-16 archive day is late; keeping the previous marks.',
    });
    await expect(rows(page)).toHaveCount(17);
    await expect(rows(page).first()).toContainText('The 2026-12-16 archive day is late');
    await expect(rows(page).first()).toContainText('Data late');
  });

  test('accessibility tree of the filters and first rows', async ({ page }) => {
    await open(page, '/events?limit=2');
    await expect(page.locator('events-page')).toMatchAriaSnapshot(`
      - heading "Events" [level=1]
      - group "Filter events":
        - text: Trial
        - combobox "Trial":
          - option "All trials" [selected]
          - option "funding carry BTC+ETH"
          - option "velez-agent hourly 5x"
          - option "trend 1d (BTC or cash)"
          - option "No trial"
        - text: Kind
        - combobox "Kind"
      - list "Event log":
        - listitem: /trend 1d \\(BTC or cash\\) marked 2026-12-15 at \\$10,000\\.00\\./
        - listitem: /velez-agent hourly 5x marked 2026-12-15 at \\$8,957\\.68\\./
      - button "Older events"
    `);
  });

  test('screenshot at 1280 and at 390 without sideways scrolling', async ({ page }) => {
    await open(page, '/events');
    await expect(rows(page)).toHaveCount(16);
    await expect(page).toHaveScreenshot('events.png', { fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('events-390.png', { fullPage: true });
  });
});
