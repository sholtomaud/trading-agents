/** Shared by the Trials, Risk and Events specs: a frozen clock and a /ws relay. */
import { expect, type Page, type WebSocketRoute } from '@playwright/test';

/** A fixed "today": the page header and every timer are deterministic, and the clock is paused. */
export const NOW = new Date('2026-12-16T09:30:00Z');

export async function freeze(page: Page) {
  await page.clock.install({ time: NOW });
  await page.clock.pauseAt(NOW);
}

/** Opens `path` with the clock frozen and waits for the stream's snapshot. */
export async function open(page: Page, path: string) {
  await freeze(page);
  await page.goto(path);
  await expect(page.getByTestId('connection')).toHaveText('Live');
}

/** Relays /ws to the real server and lets the test inject messages into the same stream. */
export async function relay(page: Page) {
  const sockets: WebSocketRoute[] = [];
  let lastSeq = 0;
  await page.routeWebSocket(/\/ws$/, (ws) => {
    sockets.push(ws);
    const server = ws.connectToServer();
    server.onMessage((m) => {
      lastSeq = Math.max(lastSeq, JSON.parse(String(m)).seq);
      ws.send(m);
    });
  });
  return {
    /** The seq the next injected message will carry (events repeat it in their data). */
    get nextSeq() {
      return lastSeq + 1;
    },
    /** Sends a message with the next seq on the newest connection. */
    send(type: string, data: unknown) {
      lastSeq += 1;
      sockets.at(-1)!.send(JSON.stringify({ v: 0, type, seq: lastSeq, ts: NOW.toISOString(), data }));
      return lastSeq;
    },
  };
}

/** The page fits the viewport width: no sideways scrolling. */
export async function expectNoOverflow(page: Page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
}
