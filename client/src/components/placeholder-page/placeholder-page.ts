import { BaseComponent } from '../../core/base-component.ts';
import { Router } from '../../core/router/router.ts';
import { store } from '../../app.ts';
import template from './placeholder-page.html?raw';
import style from './placeholder-page.css?raw';

const PAGES: Record<string, { title: string; what: string }> = {
  '/trials': { title: 'Trials', what: 'One page per frozen candidate, with its equity against BTC and its trades.' },
  '/risk': { title: 'Risk', what: 'Drawdown, exposure, fees and estimated funding across the trials.' },
  '/events': { title: 'Events', what: 'The full event log.' },
};

/** Stands in for the Trials, Trial, Risk and Events pages until work package 6. */
export class PlaceholderPage extends BaseComponent {
  /** Set by the router; `id` for `/trials/:id`. */
  params: Record<string, string> = {};
  private readonly onChange = () => this.render();

  constructor() {
    super(template, style);
  }

  connected() {
    store.addEventListener('change', this.onChange);
    this.render();
  }

  disconnectedCallback() {
    store.removeEventListener('change', this.onChange);
  }

  private render() {
    const path = Router.getInstance().currentPath.split('?')[0];
    let title: string;
    let what: string;
    const id = this.params.id;
    if (id) {
      const trial = store.getState().trials.find((t) => t.id === id);
      title = trial?.name ?? id;
      what = 'The trial page: equity against BTC, trades, candidate details and caveat.';
    } else {
      ({ title, what } = PAGES[path] ?? { title: path, what: '' });
    }
    this.querySelector('h1')!.textContent = title;
    this.querySelector('.what')!.textContent = what;
    document.title = `${title} · Trading Agents`;
  }
}

customElements.define('placeholder-page', PlaceholderPage);
