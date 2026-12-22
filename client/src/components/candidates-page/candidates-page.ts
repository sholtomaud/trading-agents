import type { LabCandidatePage, LabRooms } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { loadMessage } from '../../services/pool-view.ts';
import {
  CANDIDATE_SHOW,
  CANDIDATE_SORTS,
  PAGE_SIZE,
  candidateRow,
  candidatesQuery,
  pageInfo,
  type CandidatesFilter,
  type CandidateShow,
  type CandidateSort,
} from '../../services/candidates-view.ts';
import { STRATEGY_VIEWS, messageHtml, pagerHtml, subTabsHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import template from './candidates-page.html?raw';
import style from './candidates-page.css?raw';

const POLL_MS = 30_000;

const options = (entries: [string, string][], selected: string) =>
  entries.map(([v, label]) => `<option value="${e(v)}"${v === selected ? ' selected' : ''}>${e(label)}</option>`).join('');

/**
 * The lab's candidates (GET /api/lab/candidates): every configuration the trainees scored, a hundred
 * at a time, with backtest scores only. Ordering by a backtest score is a way to find candidates,
 * never a rank. Each row opens the candidate's full configuration. Filters live in the query string
 * (?room=&family=&show=&sort=&page=).
 */
export class CandidatesPage extends BaseComponent {
  /** Set by the router. */
  query: Record<string, string> = {};
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private last = '';
  private filter: CandidatesFilter = {};

  constructor() {
    super(template, pool + style);
  }

  init() {
    this.querySelector('.cp-tabs')!.innerHTML = subTabsHtml('Strategy views', STRATEGY_VIEWS, '/strategies/candidates');
    const q = this.query;
    const page = Math.max(1, Number.parseInt(q.page ?? '1', 10) || 1);
    this.filter = {
      room: q.room ?? '',
      family: q.family ?? '',
      show: (q.show ?? '') as CandidateShow,
      sort: (q.sort ?? 'validation') as CandidateSort,
      offset: (page - 1) * PAGE_SIZE,
    };
    this.select('show').innerHTML = options(CANDIDATE_SHOW, this.filter.show ?? '');
    this.select('sort').innerHTML = options(CANDIDATE_SORTS, this.filter.sort ?? 'validation');
    this.select('room').innerHTML = options([['', 'All rooms']], '');
    this.select('family').innerHTML = options([['', 'All families']], '');
    this.delegate('change', 'select', () => {
      this.filter = {
        room: this.select('room').value,
        family: this.select('family').value,
        show: this.select('show').value as CandidateShow,
        sort: this.select('sort').value as CandidateSort,
        offset: 0,
      };
      this.syncUrl();
      void this.load();
    });
  }

  connected() {
    document.title = 'Lab candidates · Trading Agents';
    this.last = '';
    void this.loadRooms();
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

  private pageQuery(offset: number): string {
    const q = new URLSearchParams();
    const f = this.filter;
    if (f.room) q.set('room', f.room);
    if (f.family) q.set('family', f.family);
    if (f.show) q.set('show', f.show);
    if (f.sort && f.sort !== 'validation') q.set('sort', f.sort);
    if (offset) q.set('page', String(offset / PAGE_SIZE + 1));
    const s = q.toString();
    return s ? `?${s}` : '';
  }

  private syncUrl() {
    history.replaceState(history.state, '', new URL(`strategies/candidates${this.pageQuery(0)}`, document.baseURI).href);
  }

  private async loadRooms() {
    const rooms: LabRooms = await this.api.labRooms();
    this.select('room').innerHTML = options(
      [['', 'All rooms'], ...rooms.rooms.map((r) => [r.id, `${r.name} (${r.families.join(', ')})`] as [string, string])],
      this.filter.room ?? ''
    );
    this.select('family').innerHTML = options(
      [['', 'All families'], ...rooms.families.map((f) => [f, f] as [string, string])],
      this.filter.family ?? ''
    );
  }

  private async load() {
    const r = await this.api.labCandidates(candidatesQuery(this.filter));
    const key = JSON.stringify(r);
    if (key === this.last) return;
    this.last = key;
    const content = this.querySelector<HTMLElement>('.content')!;
    if (r.state !== 'ok') {
      this.querySelector('.notice')!.innerHTML = messageHtml(loadMessage(r.state === 'missing' ? 'starting' : r.state, 'strategy'));
      content.hidden = true;
      return;
    }
    this.querySelector('.notice')!.innerHTML = '';
    content.hidden = false;
    this.render(r.data);
  }

  private render(p: LabCandidatePage) {
    const n = (x: number) => x.toLocaleString('en-US');
    this.querySelector('.cp-note')!.innerHTML =
      `<strong>Backtest only.</strong> ${e(p.note)} ${n(p.evaluations)} evaluations in the trial ledger so far.`;
    this.querySelector('[data-testid="count"]')!.textContent = `${n(p.total)} candidates`;
    const rows = p.candidates.map(candidateRow);
    const offset = this.filter.offset ?? 0;
    this.querySelector('.cp-table')!.innerHTML = rows.length
      ? `<thead><tr><th scope="col">Candidate</th><th scope="col">Trainee</th><th scope="col">Room</th>` +
        `<th scope="col">Family</th><th scope="col">Parameters</th><th scope="col">Symbols</th>` +
        `<th scope="col" class="r">Train Sharpe</th><th scope="col" class="r">Validation Sharpe</th>` +
        `<th scope="col" class="r">Evaluations</th><th scope="col">Stage</th></tr></thead><tbody>` +
        rows
          .map(
            (c) => `<tr><td><a class="name" href="${e(c.href)}">${e(c.name)}</a></td>
              <td><a href="${e(c.agentHref)}">${e(c.agent)}</a></td><td>${e(c.room)}</td><td>${e(c.family)}</td>
              <td class="params">${e(c.params)}</td><td>${e(c.symbols)}</td>
              <td class="r bt">${e(c.train)}</td><td class="r bt">${e(c.validation)}</td><td class="r">${e(c.evaluations)}</td>
              <td><span class="stage ${c.stage === 'graduated' ? 'graduated' : ''}">${
                c.strategyHref ? `<a href="${e(c.strategyHref)}">graduated →</a>` : e(c.stage)
              }</span></td></tr>`
          )
          .join('') +
        '</tbody>'
      : `<tbody><tr><td class="none">${
          p.total === 0 && offset === 0
            ? "No candidates yet. The lab scores them only while [lab] and [compute] are enabled in the server's config.ini."
            : 'No candidates match these filters.'
        }</td></tr></tbody>`;
    this.querySelector('.cp-pager')!.innerHTML = pagerHtml(
      pageInfo(p.total, offset, PAGE_SIZE),
      (o) => `/strategies/candidates${this.pageQuery(o)}`,
      'candidates'
    );
  }
}

customElements.define('candidates-page', CandidatesPage);
