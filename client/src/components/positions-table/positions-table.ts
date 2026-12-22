import { BaseComponent } from '../../core/base-component.ts';
import { escapeHtml as e } from '../../services/format.ts';
import type { PositionRow } from '../../services/home-view.ts';
import template from './positions-table.html?raw';
import style from './positions-table.css?raw';

const INBOX = `<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 13h5l1.5 3h5L16 13h5M5 5h14l2 8v6H3v-6l2-8z"/></svg>`;

/** Every open paper position across the trials. */
export class PositionsTable extends BaseComponent {
  #rows: PositionRow[] = [];

  constructor() {
    super(template, style);
  }

  set rows(rows: PositionRow[]) {
    this.#rows = rows;
    if (this.isConnected) this.render();
  }

  connected() {
    this.render();
  }

  private render() {
    const body = this.querySelector('.body');
    if (!body) return;
    body.innerHTML = this.#rows.length
      ? `<ul>${this.#rows
          .map(
            (r) => `<li>
              <span class="dot" aria-hidden="true"></span>
              <span><div class="name">${e(r.trial)}</div><div class="detail num">${e(r.detail)}</div></span>
              <span class="side ${r.tone}">${e(r.side)}</span>
            </li>`
          )
          .join('')}</ul>`
      : `<div class="empty">${INBOX}<strong>No open positions</strong>
          <span>Every trial is flat or in cash. Positions open when a frozen strategy signals an entry.</span></div>`;
  }
}

customElements.define('positions-table', PositionsTable);
