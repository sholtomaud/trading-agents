import { BaseComponent } from '../../core/base-component.ts';
import { marketsStore } from '../../app.ts';
import '../market-panel/market-panel.ts';
import template from './market-rail.html?raw';
import style from './market-rail.css?raw';

/**
 * The market panels in a page's margins: on both sides of a wide window, on the right of a laptop's, and under
 * the page on anything narrower. Takes no space on a server whose market panels are off.
 */
export class MarketRail extends BaseComponent {
  private readonly onChange = () => this.render();

  constructor() {
    super(template, style);
  }

  connected() {
    marketsStore.addEventListener('change', this.onChange);
    this.render();
  }

  disconnectedCallback() {
    marketsStore.removeEventListener('change', this.onChange);
    document.documentElement.classList.remove('has-market-rail');
  }

  private render() {
    const { message } = marketsStore.getState();
    if (!message) return; // Before the first message, or reconnecting: leave the page as it is.
    this.querySelector('aside')!.hidden = !message.enabled;
    document.documentElement.classList.toggle('has-market-rail', message.enabled);
  }
}

customElements.define('market-rail', MarketRail);
