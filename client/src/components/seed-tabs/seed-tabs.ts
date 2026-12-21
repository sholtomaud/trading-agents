import { BaseComponent } from '../../core/base-component.ts';
import { Router } from '../../core/router/router.ts';
import { SEED_TABS, currentSeedTab } from '../../services/nav.ts';
import { escapeHtml as e } from '../../services/format.ts';
import template from './seed-tabs.html?raw';
import style from './seed-tabs.css?raw';

/**
 * The seed trials' sub-tabs (overview, live positions, risk) and one line on what the seed trials
 * are, at the top of each of their pages.
 */
export class SeedTabs extends BaseComponent {
  constructor() {
    super(template, style);
  }

  connected() {
    const here = currentSeedTab(Router.getInstance().currentPath);
    this.querySelector('.tabs')!.innerHTML = SEED_TABS.map(
      (t) => `<a href="${e(t.href)}"${t.href === here ? ' aria-current="page"' : ''}>${e(t.label)}</a>`
    ).join('');
  }
}

customElements.define('seed-tabs', SeedTabs);
