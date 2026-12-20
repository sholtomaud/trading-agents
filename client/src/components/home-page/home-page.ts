import { BaseComponent } from '../../core/base-component.ts';
import { store } from '../../app.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { seedTrialsPart } from '../../services/page-context.ts';
import { formatLongDate } from '../../services/format.ts';
import { kpis, markedToLine, positionRows, recentActivity } from '../../services/home-view.ts';
import type { AppState } from '../../services/stream-client.ts';
import '../kpi-row/kpi-row.ts';
import '../trial-card/trial-card.ts';
import '../positions-table/positions-table.ts';
import '../activity-list/activity-list.ts';
import '../fund-overview/fund-overview.ts';
import type { KpiRow } from '../kpi-row/kpi-row.ts';
import type { TrialCard } from '../trial-card/trial-card.ts';
import type { PositionsTable } from '../positions-table/positions-table.ts';
import type { ActivityList } from '../activity-list/activity-list.ts';
import template from './home-page.html?raw';
import style from './home-page.css?raw';

const PLUG = `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 2v6M15 2v6M6 8h12v3a6 6 0 0 1-12 0V8zM12 17v5M3 3l18 18"/></svg>`;

/**
 * Home: the fund overview (floors, top strategies, lab, gate settings), then the seed trials' KPI
 * row, a card per trial, open positions and recent activity, from the stream store.
 */
export class HomePage extends BaseComponent {
  private readonly onChange = () => this.render(store.getState());
  /** The parts of the state the page shows; a change elsewhere (prices) skips the render. */
  private last: unknown[] = [];

  constructor() {
    super(template, style);
  }

  connected() {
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

    const loaded = s.serverId !== null;
    const marked = markedToLine(s.trials);
    this.querySelector('[data-testid="subtitle"]')!.textContent =
      formatLongDate(Date.now()) + (marked ? ` · ${marked}` : '');

    const notice = this.querySelector('.notice')!;
    if (s.connection === 'offline' && !loaded) {
      const retry = s.retryInMs === null ? '' : ` Retrying in ${Math.round(s.retryInMs / 1000)} s.`;
      notice.innerHTML = `<div class="offline" role="alert">${PLUG}<div><strong>Server offline</strong>
        <p>The agent server can't be reached, so there are no trials to show yet.${retry}</p></div></div>`;
    } else if (s.connection === 'offline') {
      notice.innerHTML = `<div class="stale" role="status">Offline. Showing the last data received; reconnecting.</div>`;
    } else if (!loaded) {
      notice.innerHTML = `<div class="connecting">Connecting to the agent server…</div>`;
    } else {
      notice.innerHTML = '';
    }

    const content = this.querySelector<HTMLElement>('.content')!;
    content.hidden = !loaded;
    if (!loaded) return;

    this.querySelector<KpiRow>('kpi-row')!.items = kpis(s.trials, s.status);
    publishContext(this, 'trials', seedTrialsPart(s.trials, s.status));
    this.renderCards(s);
    this.querySelector<PositionsTable>('positions-table')!.rows = positionRows(s.trials);
    this.querySelector<ActivityList>('activity-list')!.events = recentActivity(s.events, 8);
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

customElements.define('home-page', HomePage);
