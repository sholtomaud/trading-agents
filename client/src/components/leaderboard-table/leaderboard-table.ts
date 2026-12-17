import type { StrategySummary } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { leaderboardRow, type LeaderboardRow, type LinkText } from '../../services/pool-view.ts';
import '../trial-sparkline/trial-sparkline.ts';
import type { TrialSparkline } from '../trial-sparkline/trial-sparkline.ts';
import pool from '../../styles/pool.css?raw';
import template from './leaderboard-table.html?raw';
import style from './leaderboard-table.css?raw';

export interface LeaderboardData {
  /** Accessible name of the table. */
  label: string;
  /** In display order. */
  strategies: StrategySummary[];
  minDays: number;
  /** `full`: every column; `compact`: forward results only (the fund overview's top five). */
  columns: 'full' | 'compact';
  showFloor: boolean;
  empty: string;
}

export const link = (l: LinkText) => (l.href ? `<a href="${e(l.href)}">${e(l.text)}</a>` : e(l.text));

/**
 * A strategy leaderboard: rank and forward paper results (which decide the rank), then the frozen
 * backtest, greyed and labelled, which never does.
 */
export class LeaderboardTable extends BaseComponent {
  #data: LeaderboardData | null = null;

  constructor() {
    super(template, pool + style);
  }

  set data(d: LeaderboardData) {
    this.#data = d;
    if (this.isConnected) this.render();
  }

  connected() {
    this.render();
  }

  private render() {
    const d = this.#data;
    const table = this.querySelector('table');
    if (!d || !table) return;
    const rows = d.strategies.map((s) => leaderboardRow(s, d.minDays));
    const none = this.querySelector<HTMLElement>('.none')!;
    none.hidden = rows.length > 0;
    none.textContent = d.empty;
    this.querySelector<HTMLElement>('.scroll')!.hidden = rows.length === 0;
    table.setAttribute('aria-label', d.label);
    const full = d.columns === 'full';
    const floor = d.showFloor;
    const lead = 2 + (floor ? 1 : 0) + (full ? 3 : 0);
    table.innerHTML =
      `<thead><tr class="groups"><th colspan="${lead}" scope="colgroup"></th>` +
      `<th colspan="5" scope="colgroup" class="fwd">Forward paper · decides rank</th>` +
      (full ? `<th colspan="2" scope="colgroup" class="bt">Backtest · never ranks</th><th colspan="3" scope="colgroup"></th>` : '<th scope="colgroup"></th>') +
      `</tr><tr><th scope="col" class="r">#</th><th scope="col">Strategy</th>` +
      (floor ? '<th scope="col">Floor</th>' : '') +
      (full ? '<th scope="col">Family</th><th scope="col">Source</th><th scope="col">Discovered by</th>' : '') +
      '<th scope="col" class="fwd">Days</th><th scope="col" class="r fwd">Return</th><th scope="col" class="r fwd">Sharpe</th>' +
      '<th scope="col" class="r fwd">Max DD</th><th scope="col" class="r fwd">vs buy &amp; hold</th>' +
      (full
        ? '<th scope="col" class="r bt">Sharpe</th><th scope="col" class="r bt">Deflated</th><th scope="col" class="r">Traders</th><th scope="col">Last 60 days</th>'
        : '') +
      '<th scope="col">Status</th></tr></thead><tbody>' +
      rows.map((r) => this.row(r, full, floor)).join('') +
      '</tbody>';
    rows.forEach((r, i) => {
      const spark = table.querySelectorAll<TrialSparkline>('tbody tr')[i]?.querySelector<TrialSparkline>('trial-sparkline');
      if (spark) spark.data = { equity: r.spark, benchmark: [], label: `${r.name}: forward equity, last 60 days` };
    });
  }

  private row(r: LeaderboardRow, full: boolean, floor: boolean): string {
    return (
      `<tr data-id="${e(r.id)}"><td class="r num">${e(r.rank)}</td>` +
      `<td><a class="name" href="${e(r.href)}">${e(r.name)}</a></td>` +
      (floor ? `<td>${e(r.floor)}</td>` : '') +
      (full ? `<td>${e(r.family)}</td><td><span class="tag">${e(r.source)}</span></td><td>${link(r.discoveredBy)}</td>` : '') +
      `<td class="days">${e(r.days)}</td>` +
      `<td class="r num ${r.retTone}">${e(r.ret)}</td><td class="r num">${e(r.sharpe)}</td>` +
      `<td class="r num">${e(r.maxDd)}</td><td class="r num ${r.vsBhTone}">${e(r.vsBh)}</td>` +
      (full
        ? `<td class="r num bt">${e(r.btSharpe)}</td><td class="r num bt">${e(r.btDeflated)}</td>` +
          `<td class="r num">${e(r.traders)}</td><td>${r.spark.length >= 2 ? '<trial-sparkline></trial-sparkline>' : '<span class="muted">—</span>'}</td>`
        : '') +
      `<td><span class="status ${e(r.statusKey)}">${e(r.status)}</span></td></tr>`
    );
  }
}

customElements.define('leaderboard-table', LeaderboardTable);
