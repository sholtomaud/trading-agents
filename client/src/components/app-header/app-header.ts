import { BaseComponent } from '../../core/base-component.ts';
import { Router } from '../../core/router/router.ts';
import { store } from '../../app.ts';
import { connectionLabel, tickerPrice } from '../../services/home-view.ts';
import { MENU, currentTab } from '../../services/nav.ts';
import { escapeHtml as e } from '../../services/format.ts';
import type { AppState } from '../../services/stream-client.ts';
import '../price-ticker/price-ticker.ts';
import '../world-clock/world-clock.ts';
import template from './app-header.html?raw';
import style from './app-header.css?raw';

/**
 * The top bar: brand, tabs, BTC/ETH from `price` messages and the connection state; below it the
 * scrolling price tape and the world clock, on every page.
 */
export class AppHeader extends BaseComponent {
  private readonly onChange = () => this.render(store.getState());
  private readonly onNavigate = () => this.markCurrent();

  constructor() {
    super(template, style);
  }

  connected() {
    this.querySelector('nav')!.innerHTML = MENU.map(
      (m) => `<a href="${e(m.href)}" title="${e(m.title)}">${e(m.label)}</a>`
    ).join('');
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

  /** `aria-current="page"` on the tab for the current path (the seed trials' pages under Seed trials). */
  private markCurrent() {
    const tab = currentTab(Router.getInstance().currentPath);
    for (const a of this.querySelectorAll('nav a')) {
      if (a.getAttribute('href') === tab) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    }
  }
}

customElements.define('app-header', AppHeader);
