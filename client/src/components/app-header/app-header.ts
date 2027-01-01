import { BaseComponent } from '../../core/base-component.ts';
import { Router } from '../../core/router/router.ts';
import { store } from '../../app.ts';
import { connectionLabel, tickerPrice } from '../../services/home-view.ts';
import { DETAILS, MENU, currentDetail, currentTab, showsMarketStrip, type MenuItem } from '../../services/nav.ts';
import { escapeHtml as e } from '../../services/format.ts';
import type { AppState } from '../../services/stream-client.ts';
import '../price-ticker/price-ticker.ts';
import '../world-clock/world-clock.ts';
import template from './app-header.html?raw';
import style from './app-header.css?raw';

const linksHtml = (items: MenuItem[]) =>
  items.map((m) => `<a href="${e(m.href)}" title="${e(m.title)}">${e(m.label)}</a>`).join('');

/**
 * The top bar: brand, tabs, BTC/ETH from `price` messages and the connection state; under it the sub-tabs of
 * Details, and the scrolling price tape and the world clock on the pages about the market or the detail.
 */
export class AppHeader extends BaseComponent {
  private readonly onChange = () => this.render(store.getState());
  private readonly onNavigate = () => this.markCurrent();

  constructor() {
    super(template, style);
  }

  connected() {
    this.querySelector('.bar nav')!.innerHTML = linksHtml(MENU);
    this.querySelector('nav.details')!.innerHTML = linksHtml(DETAILS);
    store.addEventListener('change', this.onChange);
    Router.getInstance().addEventListener('navigate', this.onNavigate);
    this.render(store.getState());
    this.markCurrent();
  }

  disconnectedCallback() {
    store.removeEventListener('change', this.onChange);
    Router.getInstance().removeEventListener('navigate', this.onNavigate);
  }

  private render(state: AppState) {
    for (const el of this.querySelectorAll<HTMLElement>('[data-symbol]')) {
      el.textContent = tickerPrice(state.prices, el.dataset.symbol!);
    }
    const badge = this.querySelector<HTMLElement>('.connection')!;
    badge.dataset.state = state.connection;
    this.querySelector('[data-testid="connection"]')!.textContent = connectionLabel(
      state.connection,
      state.retryInMs
    );
  }

  /** `aria-current="page"` on the tab, and the Details sub-tab, for the current path. */
  private markCurrent() {
    const path = Router.getInstance().currentPath;
    const detail = currentDetail(path);
    const mark = (selector: string, current: string | null) => {
      for (const a of this.querySelectorAll(`${selector} a`)) {
        if (a.getAttribute('href') === current) a.setAttribute('aria-current', 'page');
        else a.removeAttribute('aria-current');
      }
    };
    mark('.bar nav', currentTab(path));
    mark('nav.details', detail);
    this.querySelector<HTMLElement>('nav.details')!.hidden = detail === null;
    this.querySelector<HTMLElement>('.live')!.hidden = !showsMarketStrip(path);
  }
}

customElements.define('app-header', AppHeader);
