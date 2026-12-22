import { test, expect, type Page, type WebSocketRoute } from '@playwright/test';
import { EMPTY_URL } from './servers.ts';
import { expectNoOverflow, NOW, open, relay } from './page-helpers.ts';

// Phase 1, the trading floor: each agent's state, intraday exposure from live prices, the
// advisory risk manager and the cash ledger. The golden server has no price feed; prices are
// injected into its stream through the /ws relay.

const row = (page: Page, name: string) => page.getByRole('table', { name: 'Agents' }).getByRole('row', { name });
const ledgerRow = (page: Page, name: string) =>
  page.getByRole('table', { name: 'Cash ledger' }).getByRole('row', { name });
const CARRY = 'funding carry BTC+ETH';
const HOURLY = 'velez-agent hourly 5x';
const TREND = 'trend 1d (BTC or cash)';
const at = NOW.toISOString();
const btc = (close: number) => ({ symbol: 'BTCUSDT', t: '2026-12-16T09:29:00Z', close });
const eth = (close: number) => ({ symbol: 'ETHUSDT', t: '2026-12-16T09:29:00Z', close });

test.describe('trading floor (golden fixtures)', () => {
  test('agents, the risk manager and the cash ledger without live prices', async ({ page }) => {
    await open(page, '/floor');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Seed trials: live positions');
    await expect(page.getByTestId('intraday')).toHaveText(
      'No live prices: intraday numbers are hidden; official marks are daily.'
    );
    await expect(page.getByTestId('advisory')).toContainText('never trades, halts or resizes anything');

    await expect(row(page, CARRY).getByTestId('state')).toHaveText('In position');
    await expect(row(page, CARRY).getByTestId('position')).toHaveText(
      'Long spot / short perp BTC, ETH · $10,000 each side at entry'
    );
    await expect(row(page, CARRY).getByTestId('exposure')).toHaveText('—');
    await expect(row(page, CARRY).getByTestId('next')).toHaveText('in 14h 30m');
    await expect(row(page, HOURLY).getByTestId('state')).toHaveText('Flat');
    await expect(row(page, HOURLY).getByTestId('next')).toHaveText('in 30m 00s');
    await expect(row(page, TREND).getByTestId('position')).toHaveText('In cash');

    const risk = page.getByRole('region', { name: 'Floor risk manager' });
    await expect(risk.getByRole('meter', { name: 'Floor gross leverage' })).toHaveAttribute(
      'aria-valuetext',
      '0.69×, limit 3.00×'
    );
    await expect(risk.getByRole('meter', { name: 'Worst trial drawdown' })).toHaveAttribute(
      'aria-valuetext',
      '12.57%, limit 20.00%'
    );
    await expect(risk.getByRole('region', { name: 'Breaches' })).toContainText('No limits breached.');

    await expect(ledgerRow(page, HOURLY)).toContainText('−$1,042.31');
    await expect(ledgerRow(page, 'Floor')).toContainText('$30,000.00');
    await expect(ledgerRow(page, 'Floor')).toContainText('$164.74');
    await expect(ledgerRow(page, CARRY).getByRole('cell').nth(5)).toHaveText('n/a');
  });

  test('a price updates exposure and leverage without a reload, and goes stale', async ({ page }) => {
    const ws = await relay(page);
    await open(page, '/floor');
    await page.evaluate(() => Object.assign(window, { sameDocument: true }));
    ws.send('price', btc(50000));
    ws.send('price', eth(1500));
    await expect(page.getByTestId('intraday')).toHaveText(
      'Intraday estimate from live prices (0 s ago); official marks are daily.'
    );
    await expect(row(page, CARRY).getByTestId('exposure')).toHaveText('$21,244');
    await expect(row(page, CARRY).getByTestId('unrealised')).toHaveText('$0.00');
    await expect(row(page, CARRY).getByTestId('leverage')).toHaveText('2.13×');
    await expect(row(page, HOURLY).getByTestId('exposure')).toHaveText('$0');

    ws.send('price', btc(51000));
    await expect(row(page, CARRY).getByTestId('exposure')).toHaveText('$21,460');
    expect(await page.evaluate(() => (window as unknown as { sameDocument?: boolean }).sameDocument)).toBe(true);

    // No new price for over two minutes: the numbers are hidden rather than shown as live.
    await page.clock.runFor(121_000);
    await expect(page.getByTestId('intraday')).toContainText('No live prices (last price 2 min ago)');
    await expect(row(page, CARRY).getByTestId('exposure')).toHaveText('—');
  });

  test('a directional position ticks its unrealised P&L with each price', async ({ page }) => {
    // Plumbing only: the relay gives the snapshot's floor an open short (not market evidence).
    let socket: WebSocketRoute | null = null;
    let lastSeq = 0;
    await page.routeWebSocket(/\/ws$/, (ws) => {
      socket = ws;
      ws.connectToServer().onMessage((m) => {
        const msg = JSON.parse(String(m));
        lastSeq = Math.max(lastSeq, msg.seq);
        if (msg.type === 'snapshot') {
          const hourly = msg.data.floor.agents.find((a: { trial_id: string }) => a.trial_id === 'hourly_5x');
          Object.assign(hourly, {
            state: 'in_position',
            base_equity: 8957.68,
            positions: [
              {
                trial_id: 'hourly_5x', symbol: 'BTCUSDT', leg: 'short', side: 'short', units: 0.2,
                entry_time: '2026-12-16T08:00:00Z', entry_price: 50000, entry_notional: 10000, ref_price: 50000,
                pnl_since: 'entry', note: null, price: null, exposure: null, unrealised_pnl: null,
              },
            ],
          });
        }
        ws.send(JSON.stringify(msg));
      });
    });
    const send = (data: unknown) =>
      socket!.send(JSON.stringify({ v: 0, type: 'price', seq: ++lastSeq, ts: at, data }));
    await open(page, '/floor');
    await expect(row(page, HOURLY).getByTestId('position')).toHaveText('Short 0.2000 BTC from $50,000.00');
    await expect(row(page, HOURLY).getByTestId('unrealised')).toHaveText('—');
    send(btc(49000));
    send(eth(1500));
    await expect(row(page, HOURLY).getByTestId('unrealised')).toHaveText('+$200.00');
    send(btc(50500));
    await expect(row(page, HOURLY).getByTestId('unrealised')).toHaveText('−$100.00');
    await expect(row(page, HOURLY).getByTestId('exposure')).toHaveText('$10,100');
  });

  test('a risk_breach event brings the breach list from the server', async ({ page }) => {
    const ws = await relay(page);
    await open(page, '/floor');
    const floor = await (await page.request.get('/api/floor')).json();
    floor.breaches = [
      {
        key: 'hourly_5x:drawdown', scope: 'trial', trial_id: 'hourly_5x', metric: 'drawdown',
        value: 0.12571493267432632, limit: 0.1, since: at,
        message:
          'Advisory: velez-agent hourly 5x drawdown 12.57% is over the 10.00% limit (from the daily marks). ' +
          'Paper only; nothing was halted.',
      },
    ];
    floor.limits.max_trial_drawdown = 0.1;
    await page.route('**/api/floor', (route) => route.fulfill({ json: floor }));
    ws.send('event', { seq: ws.nextSeq, ts: at, kind: 'risk_breach', trial_id: 'hourly_5x', message: floor.breaches[0].message });
    const breaches = page.getByRole('region', { name: 'Breaches' });
    await expect(breaches).toContainText('velez-agent hourly 5x · drawdown');
    await expect(breaches).toContainText('12.57% over 10.00%');
    await expect(breaches).toContainText('nothing was halted');
    await expect(page.getByRole('meter', { name: 'Worst trial drawdown' })).toHaveAttribute(
      'aria-valuetext',
      '12.57%, limit 10.00%'
    );
  });

  test('accessibility tree of the risk manager', async ({ page }) => {
    await open(page, '/floor');
    await expect(page.getByRole('region', { name: 'Floor risk manager' })).toMatchAriaSnapshot(`
      - region "Floor risk manager":
        - heading "Floor risk manager" [level=2]
        - group "Floor equity": Floor equity $28,933 last daily marks
        - group "Gross exposure": Gross exposure $20,000 at entry prices / last close
        - group "Net exposure": Net exposure — needs live prices
        - group "Unrealised P&L": Unrealised P&L — needs live prices
        - text: Floor gross leverage
        - strong: 0.69×
        - meter "Floor gross leverage"
        - text: at entry prices / last close, no live prices limit 3.00× Floor drawdown
        - strong: 4.28%
        - meter "Floor drawdown"
        - text: from the $30,226 peak of the summed daily marks limit 10.00% Worst trial drawdown
        - strong: 12.57%
        - meter "Worst trial drawdown"
        - text: velez-agent hourly 5x limit 20.00%
        - region "Breaches":
          - heading "Breaches" [level=3]
          - paragraph: No limits breached.
    `);
  });

  test('screenshot with live prices at 1280 and at 390 without sideways scrolling', async ({ page }) => {
    const ws = await relay(page);
    await open(page, '/floor');
    ws.send('price', btc(50000));
    ws.send('price', eth(1500));
    await expect(row(page, CARRY).getByTestId('exposure')).toHaveText('$21,244');
    await expect(page).toHaveScreenshot('floor.png', { fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await expectNoOverflow(page);
    await expect(page).toHaveScreenshot('floor-390.png', { fullPage: true });
  });

  test('the Live positions tab under Seed trials', async ({ page }) => {
    await open(page, '/trials');
    await page.getByRole('group', { name: 'Seed trials' }).getByRole('link', { name: 'Live positions' }).click();
    await expect(page).toHaveURL('/floor');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Seed trials: live positions');
    await expect(page.getByRole('navigation').getByRole('link', { name: 'Seed trials' })).toHaveAttribute(
      'aria-current',
      'page'
    );
  });
});

test.describe('trading floor waiting for the first day (no run files)', () => {
  test.use({ baseURL: EMPTY_URL });

  test('every agent waits, with nothing deployed', async ({ page }) => {
    await open(page, '/floor');
    for (const name of [CARRY, HOURLY, TREND]) {
      await expect(row(page, name).getByTestId('state')).toHaveText('Waiting');
      await expect(row(page, name).getByTestId('next')).toHaveText('after the first day');
    }
    await expect(ledgerRow(page, 'Floor')).toContainText('$30,000.00');
    await expect(page).toHaveScreenshot('floor-waiting.png', { fullPage: true });
  });
});
