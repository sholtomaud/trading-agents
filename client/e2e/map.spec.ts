import { test, expect, type Page } from '@playwright/test';
import type { FloorDetail, Headline } from '../../contract/types.ts';
import { expectNoOverflow, freeze, open } from './page-helpers.ts';

// The drill-down map ('/map'). Loaded tests compare it with what the golden server returns; the
// cluster colours, the live refresh and the accessibility snapshot use route-mocked data.

const mask = (page: Page) => [page.locator('price-ticker'), page.locator('world-clock'), page.getByTestId('as-of')];
const map = (page: Page) => page.getByTestId('map');
const level = (page: Page, name: string) => map(page).getByRole('list', { name, exact: true });
const nodes = (page: Page, name: string) => level(page, name).getByRole('listitem');
const nodeNamed = (page: Page, name: string) => map(page).locator('.node').filter({ has: page.locator('.label', { hasText: new RegExp(`^${esc(name)}$`) }) });
const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const expand = (page: Page, name: string) => map(page).getByRole('button', { name: `Expand ${name}`, exact: true });

const HEADLINE: Headline = {
  as_of: '2026-12-16T00:00:00Z',
  paper_note: 'Trading income is paper; costs are real.',
  indicators: [
    { key: 'runway', label: 'Runway', value: 14, value_text: '14 months (8 to 24)', detail: 'P(close within 12 months) 18%', status: 'warn', trend: 'down', better: 'up', paper: true, glossary: 'runway', link: '/ceo/runway' },
    { key: 'net_cash_flow', label: 'Net cash flow, 30 days', value: -120, value_text: '−$120', detail: 'income $40 paper − costs $160', status: 'critical', trend: 'up', better: 'up', paper: true, glossary: 'net_cash_flow', link: '/ceo/treasury' },
    { key: 'drawdown', label: 'Drawdown against the limit', value: null, value_text: '', detail: 'no complete day yet', status: 'unknown', trend: null, better: 'down', paper: true, glossary: 'drawdown', link: '/risk' },
    { key: 'return_vs_benchmark', label: 'Return after costs vs benchmark', value: 1.2, value_text: '+1.2 pts', detail: 'Sharpe 0.8', status: 'ok', trend: 'flat', better: 'up', paper: true, glossary: 'return_vs_benchmark', link: '/' },
    { key: 'directives', label: 'Directive compliance', value: 0, value_text: 'None in force', detail: 'No enforced directive is in force.', status: 'ok', trend: null, better: 'down', paper: false, glossary: 'directives', link: '/ceo/directives' },
  ],
  alerts: [],
};

test.describe('loaded (golden fixtures)', () => {
  test.beforeEach(async ({ page }) => {
    await open(page, '/map');
    await expect(nodes(page, 'The five headline numbers').first()).toBeVisible();
  });

  test('heading, and Map is a sub-tab of Details', async ({ page }) => {
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Map');
    const nav = page.getByRole('navigation');
    await expect(nav.getByRole('link', { name: 'Details' })).toHaveAttribute('aria-current', 'page');
    await expect(nav.getByRole('link', { name: 'Map' })).toHaveAttribute('aria-current', 'page');
  });

  test('the five headline indicators in order, with their status words and links', async ({ page, request }) => {
    const h = (await (await request.get('/api/headline')).json()) as Headline;
    const words: Record<string, string> = { ok: 'On track', warn: 'Watch', critical: 'Critical', unknown: 'Unknown' };
    const items = nodes(page, 'The five headline numbers');
    await expect(items).toHaveCount(5);
    for (const [i, ind] of h.indicators.entries()) {
      const item = items.nth(i);
      await expect(item.locator('.label')).toHaveText(ind.label);
      await expect(item).toHaveAttribute('data-status', ind.status);
      await expect(item.locator('.status')).toHaveText(words[ind.status]);
      await expect(item.getByTestId('value')).toHaveText(ind.value_text.trim() || 'unknown');
      await expect(item.getByRole('link', { name: `Open page for ${ind.label}` })).toHaveAttribute('href', ind.link);
    }
    await expect(page.getByTestId('paper-note')).toHaveText(h.paper_note);
    await expect(page.getByTestId('as-of')).toContainText('As of');
  });

  test('return vs benchmark opens into the two floors, and a floor into its clusters', async ({ page }) => {
    await expand(page, 'Return after costs vs benchmark').click();
    const floors = nodes(page, 'Inside Return after costs vs benchmark');
    await expect(floors).toHaveCount(2);
    await expect(floors.locator('.label')).toHaveText(['Directional', 'Market-neutral']);
    await expect(floors.nth(0).getByRole('link', { name: 'Open page for Directional' })).toHaveAttribute('href', '/floors/directional');
    await expect(map(page).getByRole('button', { name: 'Fold Return after costs vs benchmark' })).toHaveAttribute('aria-expanded', 'true');

    await nodeNamed(page, 'Directional').locator('.detail').click();
    const clusters = nodes(page, 'Inside Directional');
    // Golden fixtures: 13 forward days, under min_days, so every strategy and trader is warming up.
    await expect(clusters.locator('.label')).toHaveText(['Strategies warming up', 'Traders warming up']);
    await expect(clusters.nth(0).locator('.status')).toHaveText('Warming up');
    await expect(clusters.nth(0).getByTestId('value')).toHaveText('2 strategies');
    await expect(clusters.nth(1).getByTestId('value')).toHaveText('5 traders');
    await expect(page.locator('.crumbs button')).toHaveText(['The fund', 'Return after costs vs benchmark', 'Directional']);
  });

  test('strategy and trader nodes link to their pages', async ({ page }) => {
    await expand(page, 'Return after costs vs benchmark').click();
    await expand(page, 'Directional').click();
    await expand(page, 'Strategies warming up').click();
    const strat = nodeNamed(page, 'velez-agent hourly 5x');
    await expect(strat).toContainText('−10.42%');
    await expect(strat.getByRole('link', { name: 'Open page for velez-agent hourly 5x' })).toHaveAttribute('href', '/strategies/hourly_5x');

    await expand(page, 'Traders warming up').click();
    const trader = nodeNamed(page, 'Directional Top 1');
    await expect(trader).toContainText('Cash: no strategy held');
    await trader.getByRole('link', { name: 'Open page for Directional Top 1' }).click();
    await expect(page).toHaveURL('/traders/directional-top1');
  });

  test('the keyboard opens and folds nodes; the path folds back', async ({ page }) => {
    const btn = expand(page, 'Runway');
    await btn.focus();
    await page.keyboard.press('Enter');
    await expect(nodes(page, 'Inside Runway').first()).toBeVisible();
    const fold = map(page).getByRole('button', { name: 'Fold Runway' });
    await expect(fold).toBeFocused();
    await expect(fold).toHaveAttribute('aria-expanded', 'true');
    await expect(nodes(page, 'Inside Runway').locator('.label')).toContainText(['Net cash flow, 30 days', 'Costs per month', 'Median runway']);

    await expand(page, 'Costs per month').focus();
    await page.keyboard.press('Space');
    await expect(nodes(page, 'Inside Costs per month').first()).toBeVisible();

    await page.locator('.crumbs').getByRole('button', { name: 'Runway' }).click();
    await expect(level(page, 'Inside Costs per month')).toHaveCount(0);
    await fold.focus();
    await page.keyboard.press('Space');
    await expect(level(page, 'Inside Runway')).toHaveCount(0);
    await expect(expand(page, 'Runway')).toHaveAttribute('aria-expanded', 'false');
  });

  test('a definition bubble from the glossary', async ({ page }) => {
    await nodes(page, 'The five headline numbers').first().locator('[data-glossary]').focus();
    await expect(page.getByRole('tooltip')).toBeVisible();
  });

  test('screenshot at 1280 × 800, a floor open', async ({ page }) => {
    await expand(page, 'Return after costs vs benchmark').click();
    await expand(page, 'Directional').click();
    await expect(nodes(page, 'Inside Directional')).toHaveCount(2);
    await expect(page).toHaveScreenshot('map.png', { fullPage: true, mask: mask(page) });
  });

  test('fits a 390 px phone without sideways scrolling', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await expand(page, 'Runway').click();
    await expect(nodes(page, 'Inside Runway').first()).toBeVisible();
    await expectNoOverflow(page);
  });
});

test.describe('a fixed headline', () => {
  test('accessibility tree of the top level', async ({ page }) => {
    await page.route('**/api/headline', (route) => route.fulfill({ json: HEADLINE }));
    await open(page, '/map');
    await expect(level(page, 'The five headline numbers')).toMatchAriaSnapshot(`
      - list "The five headline numbers":
        - listitem:
          - text: Runway Watch 14 months (8 to 24)
          - paragraph: P(close within 12 months) 18%
          - button "Expand Runway" [expanded=false]
          - link "Open page for Runway":
            - /url: /ceo/runway
        - listitem:
          - text: Net cash flow, 30 days Critical −$120
          - paragraph: income $40 paper − costs $160
          - button "Expand Net cash flow, 30 days" [expanded=false]
          - link "Open page for Net cash flow, 30 days":
            - /url: /ceo/treasury
        - listitem:
          - text: Drawdown against the limit Unknown unknown
          - paragraph: no complete day yet
          - button "Expand Drawdown against the limit" [expanded=false]
          - link "Open page for Drawdown against the limit":
            - /url: /risk
        - listitem:
          - text: Return after costs vs benchmark On track +1.2 pts
          - paragraph: Sharpe 0.8
          - button "Expand Return after costs vs benchmark" [expanded=false]
          - link "Open page for Return after costs vs benchmark":
            - /url: /
        - listitem:
          - text: Directive compliance On track None in force
          - paragraph: No enforced directive is in force.
          - button "Expand Directive compliance" [expanded=false]
          - link "Open page for Directive compliance":
            - /url: /ceo/directives
    `);
  });

  test('a refresh updates values in place and keeps the open path', async ({ page }) => {
    let headline = HEADLINE;
    await page.route('**/api/headline', (route) => route.fulfill({ json: headline }));
    await open(page, '/map');
    await expand(page, 'Return after costs vs benchmark').click();
    await expect(nodes(page, 'Inside Return after costs vs benchmark')).toHaveCount(2);
    headline = {
      ...HEADLINE,
      indicators: HEADLINE.indicators.map((i) => (i.key === 'return_vs_benchmark' ? { ...i, value_text: '−0.4 pts', status: 'warn' } : i)),
    };
    await page.clock.runFor(30_000);
    const ret = nodeNamed(page, 'Return after costs vs benchmark');
    await expect(ret.getByTestId('value')).toHaveText('−0.4 pts');
    await expect(ret.locator('.status')).toHaveText('Watch');
    await expect(nodes(page, 'Inside Return after costs vs benchmark')).toHaveCount(2);
  });
});

test.describe('clusters by health (route-mocked floor)', () => {
  test('red, orange and green clusters, each with its status word', async ({ page, request }) => {
    const golden = (await (await request.get('/api/floors/directional')).json()) as FloorDetail;
    const [s0, s1] = golden.leaderboard;
    const [t0, t1, t2] = golden.traders_list;
    const fwd = { days: 30, return_pct: 2, sharpe: 1.1, max_drawdown: 0.01, vs_benchmark_pct: 1, trades: 3 };
    const detail: FloorDetail = {
      ...golden,
      leaderboard: [
        { ...s0, status: 'probation', rank: 1, forward: { ...fwd, max_drawdown: 0.25 }, spark: [1, 0.75] },
        { ...s1, status: 'active', rank: 2, forward: { ...fwd, vs_benchmark_pct: -3 }, spark: [1, 1.01] },
        { ...s1, id: 'good_one', name: 'A good one', status: 'active', rank: 3, forward: fwd, spark: [1, 1.02] },
      ],
      traders_list: [
        { ...t0, forward: fwd, spark: [1, 1.02] },
        { ...t1, forward: fwd, spark: [1, 0.85] },
        { ...t2, forward: { ...fwd, vs_benchmark_pct: -1 }, spark: [1, 1.0] },
      ],
    };
    await page.route('**/api/floors/directional', (route) => route.fulfill({ json: detail }));
    await open(page, '/map');
    await expand(page, 'Return after costs vs benchmark').click();
    await expand(page, 'Directional').click();
    const clusters = nodes(page, 'Inside Directional');
    await expect(clusters.locator('.label')).toHaveText([
      'Strategies on probation, retired or breached',
      'Strategies near a limit',
      'Strategies doing well',
      'Traders past a limit',
      'Traders near a limit',
      'Traders doing well',
    ]);
    await expect(clusters.locator('.status')).toHaveText(['Critical', 'Watch', 'On track', 'Critical', 'Watch', 'On track']);
    for (const [i, h] of ['red', 'orange', 'green', 'red', 'orange', 'green'].entries()) {
      await expect(clusters.nth(i)).toHaveAttribute('data-health', h);
    }
    await expand(page, 'Strategies doing well').click();
    await expect(nodeNamed(page, 'A good one').getByRole('link', { name: 'Open page for A good one' })).toHaveAttribute('href', '/strategies/good_one');
  });
});

test.describe('the treasury is not running', () => {
  test('a 503 says so', async ({ page }) => {
    await page.route('**/api/headline', (route) => route.fulfill({ status: 503, json: { detail: 'the treasury is not running' } }));
    await open(page, '/map');
    await expect(page.getByTestId('pool-message').locator('strong')).toHaveText('The treasury is not running yet');
    await expect(map(page)).toBeHidden();
  });

  test('no server says so', async ({ page }) => {
    await freeze(page);
    await page.route('**/api/headline', (route) => route.abort());
    await page.goto('/map');
    await expect(page.getByTestId('pool-message')).toContainText('Server unreachable');
  });

  test('a floor that cannot be fetched says so in place', async ({ page }) => {
    await page.route('**/api/floors/directional', (route) => route.fulfill({ status: 503, json: { detail: 'starting' } }));
    await open(page, '/map');
    await expand(page, 'Return after costs vs benchmark').click();
    await expand(page, 'Directional').click();
    await expect(map(page).getByRole('status')).toContainText('not ready yet');
  });
});
