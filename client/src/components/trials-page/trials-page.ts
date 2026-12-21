import { BaseComponent } from '../../core/base-component.ts';
import { store } from '../../app.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { trialsPart } from '../../services/page-context.ts';
import { escapeHtml as e, formatLongDate } from '../../services/format.ts';
import { kpis, markedToLine, positionRows, recentActivity } from '../../services/home-view.ts';
import { trialListRow } from '../../services/trial-view.ts';
import type { AppState } from '../../services/stream-client.ts';
import '../seed-tabs/seed-tabs.ts';
import '../kpi-row/kpi-row.ts';
import '../trial-card/trial-card.ts';
import '../positions-table/positions-table.ts';
import '../activity-list/activity-list.ts';
import type { ActivityList } from '../activity-list/activity-list.ts';
import type { KpiRow } from '../kpi-row/kpi-row.ts';
import type { TrialCard } from '../trial-card/trial-card.ts';
import type { PositionsTable } from '../positions-table/positions-table.ts';
import { connectionNotice } from '../connection-notice.ts';
import template from './trials-page.html?raw';
import style from './trials-page.css?raw';

const COLUMNS = ['Engine', 'Status', 'Days', 'P&L', 'Return', 'vs BTC', 'Max drawdown'];

/**
 * The seed trials: the three velez-agent candidates on their own paper capital. Their KPI row, a
 * card per trial, open positions and every trial in one table, each linking to its page. (These
 * were Home's lower half before the fund overview took Home over.)
 */
export class TrialsPage extends BaseComponent {
  private readonly onChange = () => this.render(store.getState());
  private last: unknown[] = [];

  constructor() {
    super(template, style);
  }

  connected() {
    document.title = 'Seed trials · Trading Agents';
    store.addEventListener('change', this.onChange);
    this.last = [];
    this.render(store.getState());
  }

  disconnectedCallback() {
    store.removeEventListener('change', this.onChange);
  }

  private render(s: AppState) {
    const deps = [s.trials, s.events, s.status, s.connection, s.retryInMs, s.serverId];
    if (deps.every((d, i) => d === this.last[i])) return;
    this.last = deps;
    const marked = markedToLine(s.trials);
    this.querySelector('[data-testid="subtitle"]')!.textContent =
      formatLongDate(Date.now()) + (marked ? ` · ${marked}` : '');
    this.querySelector('.notice')!.innerHTML = connectionNotice(s);
    const content = this.querySelector<HTMLElement>('.content')!;
    content.hidden = s.serverId === null;
    if (s.serverId === null) return;
    this.querySelector<KpiRow>('kpi-row')!.items = kpis(s.trials, s.status);
    this.renderCards(s);
    this.querySelector<PositionsTable>('positions-table')!.rows = positionRows(s.trials);
    const seed = new Set(s.trials.map((t) => t.id));
    this.querySelector<ActivityList>('activity-list')!.events = recentActivity(
      s.events.filter((ev) => ev.trial_id !== null && seed.has(ev.trial_id)),
      8
    );
    const body = this.querySelector('.trials-table')!;
    const rows = s.trials.map(trialListRow);
    publishContext(this, 'trials', trialsPart(s.trials));
    const cell = (label: string, value: string, cls = '') =>
      `<td role="cell" data-label="${e(label)}" class="${cls}">${value}</td>`;
    body.innerHTML = `<div class="panel"><table role="table" aria-label="Paper trials" class="num">
      <thead role="rowgroup"><tr role="row"><th role="columnheader">Trial</th>${COLUMNS.map((c) => `<th role="columnheader" class="${c === 'Engine' || c === 'Status' ? 'l' : ''}">${e(c)}</th>`).join('')}</tr></thead>
      <tbody role="rowgroup">${rows
        .map(
          (r) => `<tr role="row">
            <td role="cell" class="name"><a href="${e(r.href)}">${e(r.name)}</a></td>
            ${cell('Engine', e(r.engine), 'l')}
            ${cell(
              'Status',
              `<span class="badge${r.status === 'halted' ? ' down' : ''}">${e(r.status)}</span>` +
                (r.estimated ? '<span class="badge warn">estimated funding</span>' : ''),
              'l'
            )}
            ${cell('Days', e(r.days))}
            ${cell('P&L', e(r.pnl), `pnl ${r.tone === 'flat' ? '' : r.tone}`)}
            ${cell('Return', e(r.ret), `ret ${r.tone === 'flat' ? '' : r.tone}`)}
            ${cell('vs BTC', e(r.vsBtc), r.vsBtcTone === 'flat' ? '' : r.vsBtcTone)}
            ${cell('Max drawdown', e(r.maxDrawdown))}
          </tr>`
        )
        .join('')}</tbody></table></div>`;
  }

  /** One card per trial, reusing the element for a trial already shown. */
  private renderCards(s: AppState) {
    const box = this.querySelector('.cards')!;
    const existing = new Map(
      [...box.querySelectorAll<TrialCard>('trial-card')].map((c) => [c.dataset.id!, c])
    );
    const cards = s.trials.map((t) => {
      const card = existing.get(t.id) ?? (document.createElement('trial-card') as TrialCard);
      card.dataset.id = t.id;
      card.trial = t;
      return card;
    });
    box.replaceChildren(...cards);
  }
}

customElements.define('trials-page', TrialsPage);
