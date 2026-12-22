import type { Event } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { store } from '../../app.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e, formatEventTime } from '../../services/format.ts';
import {
  filterEvents,
  hasOlder,
  kindLabel,
  KIND_GROUPS,
  liveSince,
  mergeEvents,
  NO_TRIAL,
  oldestSeq,
} from '../../services/events-view.ts';
import type { AppState } from '../../services/stream-client.ts';
import template from './events-page.html?raw';
import style from './events-page.css?raw';

const DEFAULT_LIMIT = 50;

/** The full event log: pages from /api/events, live events from the stream on top, filters. */
export class EventsPage extends BaseComponent {
  /** Set by the router: `?limit=` sets the page size. */
  query: Record<string, string> = {};
  private readonly api = new Api(document.baseURI);
  private readonly onChange = () => this.render(store.getState());
  /** Pages fetched so far, newest first. */
  private pages: Event[] = [];
  /** Newest seq of the first page; stream events after it are live. Null until it loads. */
  private since: number | null = null;
  private more = false;
  private loading = false;
  private error: string | null = null;
  private trialsKey: unknown = null;

  constructor() {
    super(template, style);
  }

  private get limit(): number {
    const n = Number(this.query.limit);
    return Number.isInteger(n) && n >= 1 && n <= 1000 ? n : DEFAULT_LIMIT;
  }

  init() {
    const kind = this.querySelector<HTMLSelectElement>('select[name="kind"]')!;
    kind.innerHTML =
      '<option value="">All kinds</option>' +
      KIND_GROUPS.map(
        (g) =>
          `<optgroup label="${e(g.label)}">` +
          g.kinds.map((o) => `<option value="${e(o.value)}">${e(o.label)}</option>`).join('') +
          '</optgroup>'
      ).join('');
    this.delegate('change', 'select', () => this.render(store.getState()));
    this.delegate('click', 'button.older', () => this.load());
  }

  connected() {
    document.title = 'Events · Trading Agents';
    store.addEventListener('change', this.onChange);
    if (this.since === null && !this.loading) this.load();
    this.render(store.getState());
  }

  disconnectedCallback() {
    store.removeEventListener('change', this.onChange);
  }

  private async load() {
    if (this.loading) return;
    this.loading = true;
    this.error = null;
    this.render(store.getState());
    try {
      const before = this.since === null ? undefined : (oldestSeq(this.pages) ?? undefined);
      const page = await this.api.events({ limit: this.limit, beforeSeq: before });
      if (this.since === null) this.since = page[0]?.seq ?? 0;
      this.pages = mergeEvents(this.pages, page);
      this.more = hasOlder(page, this.limit);
    } catch (err) {
      this.error = (err as Error).message;
    } finally {
      this.loading = false;
      this.render(store.getState());
    }
  }

  private renderTrialOptions(s: AppState) {
    if (this.trialsKey === s.trials) return;
    this.trialsKey = s.trials;
    const select = this.querySelector<HTMLSelectElement>('select[name="trial"]')!;
    const value = select.value;
    select.innerHTML =
      '<option value="">All trials</option>' +
      s.trials.map((t) => `<option value="${e(t.id)}">${e(t.name)}</option>`).join('') +
      `<option value="${NO_TRIAL}">No trial</option>`;
    select.value = value;
  }

  private render(s: AppState) {
    this.renderTrialOptions(s);
    const body = this.querySelector('.body')!;
    const foot = this.querySelector('.foot')!;
    const count = this.querySelector('[data-testid="count"]')!;

    if (this.since === null) {
      body.innerHTML = `<p class="msg-line">${this.error ? `Events could not be loaded: ${e(this.error)}` : 'Loading events…'}</p>`;
      foot.innerHTML = this.error ? '<button type="button" class="older">Try again</button>' : '';
      count.textContent = '';
      return;
    }

    const live = new Set(liveSince(s.events, this.since).map((ev) => ev.seq));
    const all = mergeEvents(liveSince(s.events, this.since), this.pages);
    const trial = this.querySelector<HTMLSelectElement>('select[name="trial"]')!.value;
    const kind = this.querySelector<HTMLSelectElement>('select[name="kind"]')!.value;
    const shown = filterEvents(all, { trial, kind });
    const names = new Map(s.trials.map((t) => [t.id, t.name]));

    body.innerHTML = shown.length
      ? `<ul aria-label="Event log">${shown
          .map(
            (ev) => `<li class="${live.has(ev.seq) ? 'live' : ''}" data-seq="${ev.seq}">
              <time class="num" datetime="${e(ev.ts)}">${e(formatEventTime(ev.ts))}</time>
              <span class="dot" data-kind="${e(ev.kind)}" aria-hidden="true"></span>
              <span class="msg">${e(ev.message)}</span>
              <span class="kind">${e(kindLabel(ev.kind))}${ev.trial_id && !names.has(ev.trial_id) ? ` · ${e(ev.trial_id)}` : ''}</span>
            </li>`
          )
          .join('')}</ul>`
      : `<p class="msg-line">No events match these filters.</p>`;

    const filtered = trial !== '' || kind !== '';
    const total = `${filtered ? `${shown.length} of ` : ''}${all.length} event${all.length === 1 ? '' : 's'}`;
    count.textContent = this.more ? `${total} loaded` : `${total} · start of the log`;
    foot.innerHTML = this.more
      ? `<button type="button" class="older"${this.loading ? ' disabled' : ''}>Older events</button>`
      : this.error
        ? `<p class="msg-line" role="alert">Older events could not be loaded: ${e(this.error)}</p>`
        : '';
  }
}

customElements.define('events-page', EventsPage);
