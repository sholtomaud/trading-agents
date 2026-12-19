import type { LabAgentPage, LabRooms } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e } from '../../services/format.ts';
import {
  agentsQuery,
  familyLabel,
  pageInfo,
  roomCards,
  SORTS,
  STATE_LABELS,
  stateChips,
  traineeRows,
  windowText,
  type AgentsFilter,
} from '../../services/trainees-view.ts';
import template from './trainees-page.html?raw';
import style from './trainees-page.css?raw';

const PAGE = 50;
const POLL_MS = 5000;

/**
 * The lab: room cards (floor, agents by state, trials, graduations, compute share, jobs, archive
 * coverage) and a paged table of every trainee agent, filtered and sorted on the server. Polls
 * the lab's endpoints while it is shown (the lab has no stream messages).
 */
export class TraineesPage extends BaseComponent {
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private filter: AgentsFilter = { room: '', state: '', family: '', sort: 'validation', offset: 0, limit: PAGE };
  private lab: LabRooms | null = null;
  private page: LabAgentPage | null = null;
  private seq = 0;

  constructor() {
    super(template, style);
  }

  init() {
    this.delegate('change', 'select', (_ev, el) => {
      const sel = el as HTMLSelectElement;
      this.filter = { ...this.filter, [sel.name]: sel.value, offset: 0 };
      void this.loadAgents();
    });
    this.delegate('click', '[data-page]', (_ev, el) => {
      const info = pageInfo(this.page?.total ?? 0, this.filter.offset, this.filter.limit);
      const to = el.dataset.page === 'prev' ? info.prev : info.next;
      if (to === null) return;
      this.filter = { ...this.filter, offset: to };
      void this.loadAgents();
    });
  }

  connected() {
    document.title = 'Trainees · Trading Agents';
    void this.load();
    this.timer = setInterval(() => void this.load(), POLL_MS);
  }

  disconnectedCallback() {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
  }

  private async load() {
    try {
      this.lab = await this.api.labRooms();
    } catch {
      this.notice('Could not reach the agent server. Retrying…');
      return;
    }
    if (!this.lab.enabled) {
      this.notice(
        'The lab is off on this server. Set <code>[lab] enabled = true</code> in server/config.ini to show the rooms, ' +
          'and <code>[compute] enabled = true</code> for them to train, then restart the server.'
      );
      return;
    }
    this.renderLab(this.lab);
    await this.loadAgents();
  }

  private async loadAgents() {
    const seq = ++this.seq;
    let page: LabAgentPage | null;
    try {
      page = await this.api.labAgents(agentsQuery(this.filter));
    } catch {
      return;
    }
    if (seq !== this.seq || !page) return;
    this.page = page;
    this.renderAgents(page);
  }

  private notice(html: string) {
    this.querySelector('.notice')!.innerHTML = `<div class="empty"><p>${html}</p></div>`;
    this.querySelector<HTMLElement>('.content')!.hidden = true;
  }

  private renderLab(lab: LabRooms) {
    this.querySelector('.notice')!.innerHTML = '';
    this.querySelector<HTMLElement>('.content')!.hidden = false;
    const w = lab.windows!;
    const g = lab.gate!;
    const status = this.querySelector<HTMLElement>('[data-testid="lab-status"]')!;
    status.classList.toggle('live', lab.running);
    status.textContent =
      (lab.running
        ? `Training: ${lab.rooms.length} rooms share the job pool; each agent runs a generation at most every ${lab.generation_seconds} s.`
        : 'Not training: [compute] is off on this server, so this is the lab as it was left.') +
      ` Windows: train ${windowText(w.train)}, validation ${windowText(w.validation)}, test ${windowText(w.test)}.` +
      ` Gate: test Sharpe ≥ ${g.min_sharpe.toFixed(2)}, ≥ ${g.min_trades} trades, beats buy-and-hold, after full costs.`;

    this.querySelector('.rooms')!.innerHTML = roomCards(lab)
      .map(
        (c) => `<article class="panel room" aria-labelledby="${e(c.id)}-title" data-room="${e(c.id)}">
          <header>
            <h3 id="${e(c.id)}-title">${e(c.title)}</h3>
            <span class="badge">${e(c.floor)}</span>
          </header>
          <p class="families">${e(c.families)} <span class="sub">on ${e(c.universe)}</span></p>
          <dl class="stats num">${c.stats.map((s) => `<div><dt>${e(s.label)}</dt><dd>${e(s.value)}</dd></div>`).join('')}</dl>
          <p class="states">${c.states
            .map((s) => `<span class="chip state-${s.state}">${e(s.label)} <strong class="num">${s.count}</strong></span>`)
            .join('')}</p>
          <p class="jobs num">Jobs: ${e(c.jobs)} · ${e(c.retired)}</p>
        </article>`
      )
      .join('');

    const options = (name: string, opts: [string, string][]) => {
      const sel = this.querySelector<HTMLSelectElement>(`select[name="${name}"]`)!;
      const want = opts.map(([v, l]) => `<option value="${e(v)}">${e(l)}</option>`).join('');
      if (sel.dataset.options !== want) {
        sel.innerHTML = want;
        sel.dataset.options = want;
      }
      sel.value = (this.filter as unknown as Record<string, string>)[name];
    };
    options('room', [['', 'All rooms'], ...lab.rooms.map((r): [string, string] => [r.id, r.name])]);
    options('state', [['', 'All states'], ...Object.entries(STATE_LABELS)]);
    options('family', [['', 'All families'], ...lab.families.map((f): [string, string] => [f, familyLabel(f)])]);
    options('sort', SORTS.map(([v, l]): [string, string] => [v, l]));
  }

  private renderAgents(page: LabAgentPage) {
    this.querySelector('[data-testid="state-counts"]')!.innerHTML = stateChips(page.counts)
      .filter((s) => s.count > 0)
      .map((s) => `<span class="chip state-${s.state}">${e(s.label)} <strong class="num">${s.count}</strong></span>`)
      .join('');
    const rows = traineeRows(page, Date.now())
      .map(
        (r) => `<tr aria-label="${e(r.id)}">
          <td data-label="Agent"><a href="${e(r.href)}">${e(r.id)}</a><span class="sub">${e(r.family)}</span></td>
          <td data-label="Room">${e(r.room)}</td>
          <td data-label="State"><span class="badge state-${r.state}" data-testid="state">${e(r.stateLabel)}</span>${
            r.note ? `<span class="sub note">${e(r.note)}</span>` : ''
          }</td>
          <td data-label="Generation" class="r num">${e(r.generation)}</td>
          <td data-label="Trials" class="r num">${e(r.trials)}</td>
          <td data-label="Best train Sharpe" class="r num ${r.trainTone === 'flat' ? '' : r.trainTone}">${e(r.train)}</td>
          <td data-label="Best validation Sharpe" class="r num ${r.validationTone === 'flat' ? '' : r.validationTone}" data-testid="validation">${e(r.validation)}</td>
          <td data-label="Test window" class="num ${r.testTone === 'flat' ? 'muted' : r.testTone}" data-testid="test">${e(r.test)}</td>
          <td data-label="Last activity" class="r num muted">${e(r.activity)}</td>
        </tr>`
      )
      .join('');
    this.querySelector('.agents')!.innerHTML = page.agents.length
      ? `<table aria-label="Trainee agents">
          <thead><tr><th>Agent</th><th>Room</th><th>State</th><th class="r">Gen</th><th class="r">Trials</th>
            <th class="r">Best train Sharpe</th><th class="r">Best validation Sharpe</th><th>Test window</th><th class="r">Last activity</th></tr></thead>
          <tbody>${rows}</tbody></table>`
      : `<p class="none">No trainees match these filters.</p>`;
    const info = pageInfo(page.total, this.filter.offset, this.filter.limit);
    this.querySelector('[data-testid="page-info"]')!.textContent = info.label;
    this.querySelector<HTMLButtonElement>('[data-page="prev"]')!.disabled = info.prev === null;
    this.querySelector<HTMLButtonElement>('[data-page="next"]')!.disabled = info.next === null;
  }
}

customElements.define('trainees-page', TraineesPage);
