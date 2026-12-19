import { BaseComponent } from '../../core/base-component.ts';
import { escapeHtml as e } from '../../services/format.ts';
import type { TradeRow } from '../../services/trial-view.ts';
import template from './trades-table.html?raw';
import style from './trades-table.css?raw';

const LIST = `<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/></svg>`;

/** A trial's open and closed trades. `rows` null while loading; `error` when the request failed. */
export class TradesTable extends BaseComponent {
  #rows: TradeRow[] | null = null;
  #error: string | null = null;

  constructor() {
    super(template, style);
  }

  set rows(rows: TradeRow[] | null) {
    this.#rows = rows;
    this.#error = null;
    if (this.isConnected) this.render();
  }

  set error(message: string) {
    this.#error = message;
    if (this.isConnected) this.render();
  }

  connected() {
    this.render();
  }

  private render() {
    const body = this.querySelector('.body');
    if (!body) return;
    if (this.#error) {
      body.innerHTML = `<p class="msg" role="alert">Trades could not be loaded: ${e(this.#error)}</p>`;
    } else if (this.#rows === null) {
      body.innerHTML = `<p class="msg">Loading trades…</p>`;
    } else if (!this.#rows.length) {
      body.innerHTML = `<div class="empty">${LIST}<strong>No trades yet</strong>
        <span>Entries and exits appear here when the frozen strategy trades.</span></div>`;
    } else {
      body.innerHTML = `<div class="scroll"><table role="table" aria-label="Trades" class="num">
        <thead role="rowgroup"><tr role="row"><th role="columnheader">Entry</th><th role="columnheader">Exit</th><th role="columnheader">Side</th><th role="columnheader" class="r">Notional</th><th role="columnheader" class="r">Fee</th><th role="columnheader" class="r">P&amp;L</th></tr></thead>
        <tbody role="rowgroup">${this.#rows
          .map(
            (r) => `<tr role="row" data-state="${r.state}">
              <td role="cell" data-label="Entry">${e(r.entry)}<span class="sub">${e(r.entryPrice)}</span></td>
              <td role="cell" data-label="Exit">${r.state === 'open' ? '<span class="badge state">open</span>' : e(r.exit)}<span class="sub">${e(r.exitPrice)}</span></td>
              <td role="cell" data-label="Side">${e(r.side)}<span class="sub">${e(r.symbol)}</span></td>
              <td role="cell" class="r" data-label="Notional">${e(r.notional)}</td>
              <td role="cell" class="r" data-label="Fee">${e(r.fee)}</td>
              <td role="cell" data-label="P&amp;L" class="r pnl ${r.tone === 'flat' ? '' : r.tone}">${e(r.pnl)}</td>
            </tr>`
          )
          .join('')}</tbody></table></div>`;
    }
  }
}

customElements.define('trades-table', TradesTable);
