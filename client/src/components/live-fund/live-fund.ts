import { BaseComponent } from '../../core/base-component.ts';
import { liveStore } from '../../app.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { glossaryAttrs } from '../../services/glossary.ts';
import { liveView, type IdleRow, type LiveRow } from '../../services/live-view.ts';
import { tilesHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import template from './live-fund.html?raw';
import style from './live-fund.css?raw';

/**
 * The fund right now: its equity, floors and open positions at the newest prices from `/ws/live`.
 * Hidden on a server without a price feed. While the socket is down the last numbers stay, marked
 * as not live.
 */
export class LiveFund extends BaseComponent {
  private readonly onChange = () => this.render();
  private last = '';

  constructor() {
    super(template, pool + style);
  }

  connected() {
    this.last = '';
    liveStore.addEventListener('change', this.onChange);
    this.render();
  }

  disconnectedCallback() {
    liveStore.removeEventListener('change', this.onChange);
  }

  private render() {
    const { message } = liveStore.getState();
    const status = this.querySelector<HTMLElement>('.lf-status')!;
    if (!message) {
      status.textContent = 'Reconnecting, prices not live';
      status.classList.remove('live');
      this.last = '';
      return;
    }
    const v = liveView(message);
    this.querySelector<HTMLElement>('.lf')!.hidden = v === null;
    const key = JSON.stringify(v);
    if (!v || key === this.last) return;
    this.last = key;
    status.textContent = v.status;
    status.classList.toggle('live', v.status === 'Live');
    this.querySelector('.tiles')!.innerHTML = tilesHtml(v.tiles, 'lf-tile');
    const note = this.querySelector<HTMLElement>('.lf-note')!;
    note.hidden = v.note === null;
    note.textContent = v.note ?? '';
    this.querySelector('.lf-summary')!.textContent = v.summary;
    const table = this.querySelector<HTMLTableElement>('.lf-open')!;
    table.hidden = v.rows.length === 0;
    table.innerHTML =
      `<thead><tr><th scope="col">Strategy</th><th scope="col"${glossaryAttrs('position')}>Position</th>` +
      `<th scope="col" class="r">Price</th><th scope="col" class="r"${glossaryAttrs('notional')}>Size</th>` +
      `<th scope="col" class="r"${glossaryAttrs('live_pnl')}>Since the mark</th>` +
      `<th scope="col" class="r"${glossaryAttrs('deployed')}>Fund money in it</th></tr></thead>` +
      `<tbody>${v.rows.map(rowHtml).join('')}</tbody>`;
    const idle = this.querySelector<HTMLTableElement>('.lf-idle')!;
    idle.hidden = v.idle.length === 0;
    idle.innerHTML =
      `<thead><tr><th scope="col">Strategy in cash</th><th scope="col">Reason</th><th scope="col"${glossaryAttrs('next_decision')}>Next decision</th>` +
      `<th scope="col" class="r"${glossaryAttrs('live_pnl')}>Fund since the mark</th>` +
      `<th scope="col" class="r"${glossaryAttrs('deployed')}>Fund money in it</th></tr></thead>` +
      `<tbody>${v.idle.map(idleHtml).join('')}</tbody>`;
  }
}

function rowHtml(r: LiveRow): string {
  return `<tr data-id="${e(r.id)}"><td><a href="${e(r.href)}">${e(r.name)}</a></td><td>${e(r.position)}</td>
    <td class="r num">${e(r.price)}</td><td class="r num">${e(r.exposure)}</td>
    <td class="r num ${r.tone}" data-testid="live-pnl">${e(r.pnl)}</td><td class="r num">${e(r.held)}</td></tr>`;
}

function idleHtml(r: IdleRow): string {
  return `<tr data-id="${e(r.id)}"><td><a href="${e(r.href)}">${e(r.name)}</a></td><td class="lf-why">${e(r.why)}</td>
    <td class="num">${e(r.next)}</td><td class="r num ${r.tone}">${e(r.pnl)}</td><td class="r num">${e(r.held)}</td></tr>`;
}

customElements.define('live-fund', LiveFund);
