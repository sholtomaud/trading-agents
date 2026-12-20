import type { Leaderboard } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { leaderboardPart, unavailablePart } from '../../services/page-context.ts';
import { Api, strategiesQuery } from '../../services/api.ts';
import { escapeHtml as e } from '../../services/format.ts';
import {
  FLOOR_LABELS,
  SORT_OPTIONS,
  STATUS_LABELS,
  filterStrategies,
  loadMessage,
  sortStrategies,
  type SortKey,
} from '../../services/pool-view.ts';
import '../leaderboard-table/leaderboard-table.ts';
import type { LeaderboardTable } from '../leaderboard-table/leaderboard-table.ts';
import { messageHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import template from './strategies-page.html?raw';
import style from './strategies-page.css?raw';

const POLL_MS = 30_000;

const options = (all: string, entries: [string, string][], selected: string) =>
  [['', all] as [string, string], ...entries]
    .map(([v, label]) => `<option value="${e(v)}"${v === selected ? ' selected' : ''}>${e(label)}</option>`)
    .join('');

/**
 * Every strategy across floors (GET /api/strategies), filtered by floor and status and sorted on
 * forward results. The filters live in the query string (?floor=&status=&sort=).
 */
export class StrategiesPage extends BaseComponent {
  /** Set by the router. */
  query: Record<string, string> = {};
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private board: Leaderboard | null = null;
  private last = '';

  constructor() {
    super(template, pool + style);
  }

  init() {
    const q = this.query;
    this.select('floor').innerHTML = options('All floors', Object.entries(FLOOR_LABELS), q.floor ?? '');
    this.select('status').innerHTML = options('Any status', Object.entries(STATUS_LABELS), q.status ?? '');
    this.select('sort').innerHTML = SORT_OPTIONS.map(
      (o) => `<option value="${o.value}"${o.value === (q.sort ?? 'forward') ? ' selected' : ''}>${e(o.label)}</option>`
    ).join('');
    this.delegate('change', 'select', () => {
      this.syncUrl();
      this.render();
    });
  }

  connected() {
    document.title = 'Strategies · Trading Agents';
    this.last = '';
    void this.load();
    this.timer = setInterval(() => void this.load(), POLL_MS);
  }

  disconnectedCallback() {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
  }

  private select(name: string) {
    return this.querySelector<HTMLSelectElement>(`select[name="${name}"]`)!;
  }

  private syncUrl() {
    const floor = this.select('floor').value;
    const status = this.select('status').value;
    const sort = this.select('sort').value;
    let q = strategiesQuery({ floor, status });
    if (sort !== 'forward') q += (q ? '&' : '?') + `sort=${encodeURIComponent(sort)}`;
    history.replaceState(history.state, '', new URL(`strategies${q}`, document.baseURI).href);
  }

  private async load() {
    const r = await this.api.strategies();
    const key = JSON.stringify(r);
    if (key === this.last) return;
    this.last = key;
    if (r.state !== 'ok') {
      this.board = null;
      const m = loadMessage(r.state === 'missing' ? 'starting' : r.state, 'strategy');
      this.querySelector('.notice')!.innerHTML = messageHtml(m);
      publishContext(this, 'strategies', unavailablePart(m));
      this.querySelector<HTMLElement>('.content')!.hidden = true;
      return;
    }
    this.board = r.data;
    publishContext(this, 'strategies', leaderboardPart(r.data));
    this.querySelector('.notice')!.innerHTML = '';
    this.querySelector<HTMLElement>('.content')!.hidden = false;
    this.render();
  }

  private render() {
    const b = this.board;
    if (!b) return;
    const floor = this.select('floor').value;
    const status = this.select('status').value;
    const sort = this.select('sort').value as SortKey;
    const rows = sortStrategies(filterStrategies(b.strategies, { floor, status }), sort);
    this.querySelector('.sp-ranked')!.innerHTML =
      `<strong>Ranked on:</strong> ${e(b.ranked_on)}. A strategy needs ${b.min_days} forward days before it ranks; until then it is ` +
      `warming up. Backtest numbers are shown greyed and never decide a rank.`;
    this.querySelector('[data-testid="count"]')!.textContent = `${rows.length} of ${b.strategies.length} strategies`;
    this.querySelector<LeaderboardTable>('.sp-table')!.data = {
      label: 'Strategies',
      strategies: rows,
      minDays: b.min_days,
      columns: 'full',
      showFloor: true,
      empty: b.strategies.length ? 'No strategies match these filters.' : 'No strategy has joined a pool yet.',
    };
  }
}

customElements.define('strategies-page', StrategiesPage);
