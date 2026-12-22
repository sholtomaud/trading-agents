import type { FloorRiskCalls } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import type { Loaded } from '../../services/api.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { glossaryAttrs } from '../../services/glossary.ts';
import { callRows } from '../../services/risk-calls-view.ts';
import pool from '../../styles/pool.css?raw';
import template from './risk-calls.html?raw';
import style from './risk-calls.css?raw';

/** What each trader on a floor decided about its own risk (keep, hedge or cut), and why. */
export class RiskCallsPanel extends BaseComponent {
  #data: Loaded<FloorRiskCalls> | null = null;

  constructor() {
    super(template, pool + style);
  }

  set data(data: Loaded<FloorRiskCalls>) {
    this.#data = data;
    if (this.isConnected) this.render();
  }

  connected() {
    this.render();
  }

  private render() {
    const d = this.#data;
    const summary = this.querySelector('.rc-summary');
    if (!d || !summary) return;
    const r = d.state === 'ok' ? d.data : null;
    summary.textContent = r ? r.summary : 'What the traders decided could not be read. Retrying…';
    // A refresh must not close what the reader opened.
    const open = [...this.querySelectorAll<HTMLDetailsElement>('details[open]')].map((x) => x.className);
    this.querySelector('.rc-body')!.innerHTML = r ? this.body(r) : '';
    for (const name of open) this.querySelector(`details.${name}`)?.setAttribute('open', '');
  }

  private body(r: FloorRiskCalls): string {
    return `${r.traders.length ? this.table(r.traders, 'Latest risk decisions', false) : ''}
      ${r.history.length ? `<details class="rc-history"><summary>Earlier changes</summary>${this.table(r.history, 'Changes in risk decisions', true)}</details>` : ''}
      ${r.rules.length ? `<details class="rc-rules"><summary>How they decide</summary><ul>${r.rules.map((x) => `<li>${e(x)}</li>`).join('')}</ul></details>` : ''}`;
  }

  private table(calls: FloorRiskCalls['traders'], label: string, dated: boolean): string {
    return `<div class="scroll"><table aria-label="${e(label)}"><thead><tr>${dated ? '<th scope="col">Date</th>' : ''}
      <th scope="col">Trader</th><th scope="col"${glossaryAttrs('risk_call')}>Decision</th>
      <th scope="col" class="r"${glossaryAttrs('current_drawdown')}>Below its peak</th><th scope="col"${glossaryAttrs('risk_call')}>Why</th></tr></thead><tbody>${callRows(calls)
        .map(
          (c) => `<tr>${dated ? `<td class="num">${e(c.date)}</td>` : ''}<td><a class="name" href="${e(c.href)}">${e(c.trader)}</a></td>
          <td class="rc-did ${c.tone}">${e(c.decision)}</td><td class="r num">${e(c.below)}</td><td class="rc-why">${e(c.reason)}</td></tr>`
        )
        .join('')}</tbody></table></div>`;
  }
}

customElements.define('risk-calls', RiskCallsPanel);
