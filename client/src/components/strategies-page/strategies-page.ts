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
import { STRATEGY_VIEWS, messageHtml, pagerHtml, subTabsHtml } from '../pool-markup.ts';
import { PAGE_SIZE, pageInfo, strategiesPageTitle } from '../../services/candidates-view.ts';
import pool from '../../styles/pool.css?raw';
import template from './strategies-page.html?raw';
import style from './strategies-page.css?raw';

const POLL_MS = 30_000;

const options = (all: string, entries: [string, string][], selected: string) =>
  [['', all] as [string, string], ...entries]
    .map(([v, label]) => `<option value="${e(v)}"${v === selected ? ' selected' : ''}>${e(label)}</option>`)
    .join('');

/**
 * Every strategy across floors (GET /api/strategies), a hundred at a time: the first page is the top
 * 100 on forward paper, later pages (?page=2, …) the rest. Filters and sorting apply to the page
 * shown and live in the query string (?floor=&status=&sort=&page=). The lab's candidates, which are
 * not strategies, are the next tab.
 */
export class StrategiesPage extends BaseComponent {
  /** Set by the router. */
  query: Record<string, string> = {};
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private board: Leaderboard | null = null;
  private candidates: number | null = null;
  private last = '';

  constructor() {
    super(template, pool + style);
  }

  private get offset(): number {
    const page = Number.parseInt(this.query.page ?? '1', 10);
    return Number.isFinite(page) && page > 1 ? (page - 1) * PAGE_SIZE : 0;
  }

  init() {
    this.querySelector('.sp-tabs')!.innerHTML = subTabsHtml('Strategy views', STRATEGY_VIEWS, '/strategies');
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
    if (this.offset) q += (q ? '&' : '?') + `page=${this.offset / PAGE_SIZE + 1}`;
    history.replaceState(history.state, '', new URL(`strategies${q}`, document.baseURI).href);
  }

  private async load() {
    const [r, c] = await Promise.all([
      // The first page is the server's default (the top 100), so its URL stays plain.
      this.api.strategies(this.offset ? { limit: PAGE_SIZE, offset: this.offset } : {}),
      this.api.labCandidates('limit=1'),
    ]);
    this.candidates = c.state === 'ok' ? c.data.total : null;
    const key = JSON.stringify([r, this.candidates]);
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
      `<strong>Ranked on:</strong> ${e(b.ranked_on.replace(/\.+$/, ''))}. ` +
      `So a strategy needs ${b.min_days} forward days before it ranks.`;
    const total = b.total || b.strategies.length;
    this.querySelector('#sp-title')!.textContent = strategiesPageTitle(this.offset, PAGE_SIZE, total);
    this.querySelector('[data-testid="count"]')!.textContent =
      total > b.strategies.length
        ? `${rows.length} of ${b.strategies.length} on this page · ${total.toLocaleString('en-US')} strategies`
        : `${rows.length} of ${total} strategies`;
    const why = this.querySelector<HTMLElement>('.sp-why')!;
    why.hidden = this.candidates === null;
    if (this.candidates !== null) {
      why.innerHTML =
        `<strong>Why ${total === 1 ? 'one strategy' : `${total.toLocaleString('en-US')} strategies`}?</strong> ` +
        `Only candidates that pass the gate become strategies (test-window Sharpe, trades and beating buy-and-hold, after full costs). ` +
        (this.candidates === 0
          ? `The lab has not scored any candidates yet, so nothing new can join: check that the lab is on in <a href="/ceo/settings?form=lab">Settings</a>.`
          : `The lab has scored <a href="/strategies/candidates">${this.candidates.toLocaleString('en-US')} candidates</a> so far; ` +
            `browse them, with their parameters, under Lab candidates.`);
    }
    this.querySelector('.sp-pager')!.innerHTML = pagerHtml(
      pageInfo(total, this.offset, PAGE_SIZE),
      (offset) => `/strategies?page=${offset / PAGE_SIZE + 1}`,
      'strategies'
    );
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
