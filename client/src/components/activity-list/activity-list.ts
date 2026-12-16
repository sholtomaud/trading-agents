import type { Event } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { escapeHtml as e, formatEventTime } from '../../services/format.ts';
import template from './activity-list.html?raw';
import style from './activity-list.css?raw';

const CLOCK = `<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>`;

/** The newest events, newest first, with a link to the full log. */
export class ActivityList extends BaseComponent {
  #events: Event[] = [];

  constructor() {
    super(template, style);
  }

  /** Already ordered and trimmed (see `recentActivity`). */
  set events(events: Event[]) {
    this.#events = events;
    if (this.isConnected) this.render();
  }

  connected() {
    this.render();
  }

  private render() {
    const body = this.querySelector('.body');
    if (!body) return;
    body.innerHTML = this.#events.length
      ? `<ul>${this.#events
          .map(
            (ev) => `<li>
              <span class="dot" data-kind="${e(ev.kind)}" aria-hidden="true"></span>
              <span class="msg">${e(ev.message)}</span>
              <time class="num" datetime="${e(ev.ts)}">${e(formatEventTime(ev.ts))}</time>
            </li>`
          )
          .join('')}</ul>`
      : `<div class="empty">${CLOCK}<strong>Quiet so far</strong>
          <span>Trial starts, daily marks, entries and exits appear here as they happen.</span></div>`;
  }
}

customElements.define('activity-list', ActivityList);
