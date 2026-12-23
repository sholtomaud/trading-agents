import { BaseComponent } from '../../core/base-component.ts';
import { PRICED_BY, panelInfo } from '../../services/markets-view.ts';
import { saveBounds } from '../../services/market-windows.ts';
import '../market-panel/market-panel.ts';
import template from './market-window.html?raw';
import style from './market-window.css?raw';

const WATCH_MS = 1000;

/** One market panel filling its own window (/markets/:panel): no header, and its place is remembered. */
export class MarketWindow extends BaseComponent {
  params: { panel?: string } = {};
  private timer: ReturnType<typeof setInterval> | null = null;
  private title0 = '';

  constructor() {
    super(template, style);
  }

  connected() {
    const info = panelInfo(this.params.panel ?? '');
    const here = this.querySelector('.here')!;
    if (!info) {
      here.innerHTML = '<p>There is no market panel at this address. <a href="/markets">See all market panels</a></p>';
      return;
    }
    here.innerHTML = `<market-panel panel="${info.id}" window></market-panel><p class="about"></p>`;
    here.querySelector('.about')!.textContent = `${info.about} ${PRICED_BY}`;
    this.title0 = document.title;
    document.title = info.title;
    document.documentElement.classList.add('market-window');
    // Browsers have no event for a moved window. A plain tab is not a window to remember.
    if (window.opener === null && !window.name.startsWith('market-')) return;
    let last = '';
    this.timer = setInterval(() => {
      const b = { left: window.screenX, top: window.screenY, width: window.innerWidth, height: window.innerHeight };
      const key = JSON.stringify(b);
      if (key !== last) saveBounds(localStorage, info.id, b);
      last = key;
    }, WATCH_MS);
  }

  disconnectedCallback() {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
    if (this.title0) document.title = this.title0;
    document.documentElement.classList.remove('market-window');
  }
}

customElements.define('market-window', MarketWindow);
