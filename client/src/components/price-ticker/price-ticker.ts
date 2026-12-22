import type { Ticker } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { liveStore, store } from '../../app.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { flashDirection, tickerHealth, tickerPrices, tickerRows, type Feed, type TickerRow } from '../../services/ticker.ts';
import template from './price-ticker.html?raw';
import style from './price-ticker.css?raw';

const POLL_MS = 30_000;
const FLASH_MS = 1200;

/**
 * The scrolling price tape: every symbol from the live socket, about once a second. Until that
 * answers, and while it is down, from GET /api/ticker (polled) and the stream's `price` messages. Display only. Marked stale when the feed lags or is down, or the server is
 * offline; says so when there are no prices rather than showing any.
 */
export class PriceTicker extends BaseComponent {
  private readonly api = new Api(document.baseURI);
  private readonly onChange = () => this.render();
  private timer: ReturnType<typeof setInterval> | null = null;
  private ticker: Ticker | null = null;
  private last = '';
  private values = new Map<string, number | null>();

  constructor() {
    super(template, style);
  }

  connected() {
    store.addEventListener('change', this.onChange);
    liveStore.addEventListener('change', this.onChange);
    this.render();
    void this.poll();
    this.timer = setInterval(() => void this.poll(), POLL_MS);
  }

  disconnectedCallback() {
    store.removeEventListener('change', this.onChange);
    liveStore.removeEventListener('change', this.onChange);
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
  }

  private async poll() {
    if (liveStore.getState().message?.live) return;
    const r = await this.api.ticker();
    if (r.state === 'ok') this.ticker = r.data;
    this.render();
  }

  private render() {
    const s = store.getState();
    const live = liveStore.getState().message;
    const rows = tickerRows(tickerPrices(this.ticker?.items ?? [], live), s.prices);
    const health = tickerHealth({
      connection: s.connection,
      streamFeed: (s.status?.feed as Feed | undefined) ?? null,
      tickerFeed: live?.feed ?? this.ticker?.feed ?? null,
      simulated: live?.simulated ?? s.floor?.simulated_prices ?? false,
      rows: rows.length,
    });
    const key = JSON.stringify([rows, health]);
    if (key === this.last) return;
    this.last = key;

    const badge = this.querySelector<HTMLElement>('.health')!;
    badge.hidden = health.text === null;
    badge.textContent = health.text ?? '';
    badge.className = `health${health.stale ? ' stale' : ''}${health.simulated ? ' simulated' : ''}`;
    const tape = this.querySelector<HTMLElement>('.tape')!;
    tape.classList.toggle('stale', health.stale);
    tape.hidden = rows.length === 0;

    const flashes = new Map<string, 'up' | 'down'>();
    for (const r of rows) {
      const dir = flashDirection(this.values.get(r.symbol), r.value);
      if (dir) flashes.set(r.symbol, dir);
      this.values.set(r.symbol, r.value);
    }
    const items = (hidden: boolean) =>
      `<ul${hidden ? ' aria-hidden="true"' : ''}>` + rows.map((r) => this.item(r, flashes.get(r.symbol))).join('') + '</ul>';
    const track = this.querySelector<HTMLElement>('.track')!;
    track.style.setProperty('--duration', `${Math.max(20, rows.length * 6)}s`);
    track.innerHTML = rows.length ? items(false) + items(true) : '';
    if (flashes.size) {
      setTimeout(() => {
        for (const li of this.querySelectorAll('li.flash-up, li.flash-down')) li.classList.remove('flash-up', 'flash-down');
      }, FLASH_MS);
    }
  }

  private item(r: TickerRow, flash: 'up' | 'down' | undefined): string {
    const change = r.change === null ? '' : ` <span class="chg ${r.tone}" title="Change over 24 hours">${e(r.change)}</span>`;
    return (
      `<li data-sym="${e(r.symbol)}"${flash ? ` class="flash-${flash}"` : ''}>` +
      `<span class="sym">${e(r.label)}</span> <span class="px num">${e(r.price)}</span>${change}</li>`
    );
  }
}

customElements.define('price-ticker', PriceTicker);
