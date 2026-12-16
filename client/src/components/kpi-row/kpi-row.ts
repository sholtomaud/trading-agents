import { BaseComponent } from '../../core/base-component.ts';
import { escapeHtml as e } from '../../services/format.ts';
import type { Kpi } from '../../services/home-view.ts';
import template from './kpi-row.html?raw';
import style from './kpi-row.css?raw';

/** The four summary tiles above the trial cards. */
export class KpiRow extends BaseComponent {
  #items: Kpi[] = [];

  constructor() {
    super(template, style);
  }

  set items(items: Kpi[]) {
    this.#items = items;
    if (this.isConnected) this.render();
  }

  connected() {
    this.render();
  }

  private render() {
    const section = this.querySelector('section');
    if (!section) return;
    section.innerHTML = this.#items
      .map((k, i) => {
        const id = `kpi-${i}`;
        return `<div class="panel kpi" role="group" aria-labelledby="${id}">
          <span class="label" id="${id}">${e(k.label)}</span>
          <span class="value num ${k.tone === 'flat' ? '' : k.tone}">${e(k.value)}</span>
          <span class="sub">${e(k.sub)}</span>
        </div>`;
      })
      .join('');
  }
}

customElements.define('kpi-row', KpiRow);
