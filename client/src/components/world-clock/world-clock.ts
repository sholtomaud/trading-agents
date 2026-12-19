import { BaseComponent } from '../../core/base-component.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { CRYPTO, HOURS_NOTE, worldClock, type WorldClock as Clock } from '../../services/world-clock.ts';
import template from './world-clock.html?raw';
import style from './world-clock.css?raw';

const localZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';

/**
 * Local time, UTC, and whether New York, London, Frankfurt, Tokyo, Hong Kong and Sydney are in
 * their regular session (holidays not included), plus crypto, which never closes. Ticks every
 * second from the page clock, so a test that freezes time sees a fixed clock.
 */
export class WorldClockElement extends BaseComponent {
  private timer: ReturnType<typeof setInterval> | null = null;
  private built = false;

  constructor() {
    super(template, style);
  }

  connected() {
    this.tick();
    this.timer = setInterval(() => this.tick(), 1000);
  }

  disconnectedCallback() {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
  }

  private tick() {
    const c = worldClock(new Date(Date.now()), localZone());
    if (!this.built) this.build(c);
    else this.update(c);
  }

  private build(c: Clock) {
    this.built = true;
    const zone = (z: Clock['local'], key: string) =>
      `<li class="zone" data-zone="${key}" title="${e(z.label === 'Local' ? `Your time (${z.zone})` : 'Coordinated Universal Time')}">` +
      `<span class="code">${e(z.label)}</span> <span class="time">${e(z.time)}</span></li>`;
    const markets = c.markets
      .map(
        (m) =>
          `<li class="mkt ${m.state}" data-market="${m.id}" title="${e(m.title)}">` +
          `<span class="dot" aria-hidden="true"></span><span class="code">${e(m.code)}</span> ` +
          `<span class="time">${e(m.time)}</span> <span class="state">${e(m.stateText)}</span></li>`
      )
      .join('');
    this.querySelector('ul')!.setAttribute('title', `Exchange status: ${HOURS_NOTE}`);
    this.querySelector('ul')!.innerHTML =
      zone(c.local, 'local') +
      zone(c.utc, 'utc') +
      '<li class="sep" aria-hidden="true"></li>' +
      markets +
      `<li class="mkt open crypto" title="${e(CRYPTO.title)}"><span class="dot" aria-hidden="true"></span>` +
      `<span class="code">${e(CRYPTO.code)}</span> <span class="state">${e(CRYPTO.stateText)}</span></li>`;
  }

  private update(c: Clock) {
    this.querySelector('[data-zone="local"] .time')!.textContent = c.local.time;
    this.querySelector('[data-zone="utc"] .time')!.textContent = c.utc.time;
    for (const m of c.markets) {
      const li = this.querySelector<HTMLElement>(`[data-market="${m.id}"]`)!;
      li.className = `mkt ${m.state}`;
      if (li.title !== m.title) li.title = m.title;
      li.querySelector('.time')!.textContent = m.time;
      li.querySelector('.state')!.textContent = m.stateText;
    }
  }
}

customElements.define('world-clock', WorldClockElement);
