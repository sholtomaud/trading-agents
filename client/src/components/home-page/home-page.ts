import { BaseComponent } from '../../core/base-component.ts';
import { store } from '../../app.ts';
import { formatLongDate } from '../../services/format.ts';
import { markedToLine, recentActivity } from '../../services/home-view.ts';
import type { AppState } from '../../services/stream-client.ts';
import '../activity-list/activity-list.ts';
import '../fund-briefing/fund-briefing.ts';
import '../fund-overview/fund-overview.ts';
import '../live-fund/live-fund.ts';
import type { ActivityList } from '../activity-list/activity-list.ts';
import { connectionNotice } from '../connection-notice.ts';
import template from './home-page.html?raw';
import style from './home-page.css?raw';


/**
 * Home: the fund overview (floors, top strategies, lab, gate settings) and recent activity. The
 * seed trials' cards and positions are on their own page (/trials).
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

    this.querySelector('.notice')!.innerHTML = connectionNotice(s);

    const content = this.querySelector<HTMLElement>('.content')!;
    content.hidden = !loaded;
    if (!loaded) return;

    this.querySelector<ActivityList>('activity-list')!.events = recentActivity(s.events, 8);
  }
}

customElements.define('home-page', HomePage);
