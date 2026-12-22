import type { FloorRisk } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import type { Loaded } from '../../services/api.ts';
import { asOfText, coinRows, limitText, positionRow, riskTiles, scenarioRows, stanceView } from '../../services/floor-risk-view.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { glossaryAttrs } from '../../services/glossary.ts';
import { tilesHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import template from './floor-risk.html?raw';
import style from './floor-risk.css?raw';

const list = (items: string[]) => (items.length ? `<ul>${items.map((x) => `<li>${e(x)}</li>`).join('')}</ul>` : '');

/** What a floor holds now, what that puts at risk and how it is hedged, or that it is not. */
export class FloorRiskPanel extends BaseComponent {
  #data: Loaded<FloorRisk> | null = null;

  constructor() {
    super(template, pool + style);
  }

  set data(data: Loaded<FloorRisk>) {
    this.#data = data;
    if (this.isConnected) this.render();
  }

  connected() {
    this.render();
  }

  private render() {
    const d = this.#data;
    const summary = this.querySelector('.fr-summary');
    if (!d || !summary) return;
    const r = d.state === 'ok' ? d.data : null;
    const stance = r && stanceView(r.stance);
    const badge = this.querySelector('.fr-stance')!;
    badge.textContent = stance?.label ?? '';
    badge.className = `fr-stance ${stance?.tone ?? ''}`;
    this.querySelector('.fr-asof')!.textContent = r ? asOfText(r) : '';
    summary.textContent = r ? r.summary : 'What this floor holds could not be read. Retrying…';
    this.querySelector('.fr-body')!.innerHTML = r ? this.body(r) : '';
  }

  private body(r: FloorRisk): string {
    const coins = coinRows(r);
    const scenarios = scenarioRows(r);
    return `<div class="tiles">${tilesHtml(riskTiles(r), 'fr-tile')}</div>
      ${r.positions.length ? this.positions(r) : ''}
      <div class="two">
        <div><h3>How the risk is hedged</h3><p data-testid="hedging">${e(r.hedging)}</p>
          ${coins.length ? `<table aria-label="Both sides of each coin"><thead><tr><th scope="col">Coin</th><th scope="col" class="r">Long</th><th scope="col" class="r">Short</th><th scope="col" class="r">Left unhedged</th></tr></thead><tbody>${coins
            .map((c) => `<tr><td>${e(c.coin)}</td><td class="r num">${e(c.long)}</td><td class="r num">${e(c.short)}</td><td class="r num">${e(c.left)}</td></tr>`)
            .join('')}</tbody></table>` : ''}
          ${r.remaining.length ? `<p class="fr-still">What the hedge does not cover:</p>${list(r.remaining)}` : ''}</div>
        <div><h3>What could be lost, and what limits it</h3>
          <dl class="facts">${scenarios
            .map((s) => `<dt${glossaryAttrs('floor_scenario')}>${e(s.label)}</dt><dd class="${s.tone}">${e(s.value)}</dd>`)
            .join('')}${r.limits
            .map((l) => `<dt${glossaryAttrs(l.key === 'drawdown' ? 'current_drawdown' : 'leverage')}>${e(l.label)}</dt><dd>${e(limitText(l))}${
              l.enforced ? '' : '<span class="fr-sub">Watched only: nothing is sold when it is passed.</span>'}</dd>`)
            .join('')}</dl>
          ${list(r.controls)}</div>
      </div>`;
  }

  private positions(r: FloorRisk): string {
    const marks = r.positions.some((p) => p.mark_price !== null);
    return `<div class="scroll"><table class="fr-held" aria-label="Positions held"><thead><tr>
      <th scope="col">Position</th><th scope="col">Market</th><th scope="col" class="r"${glossaryAttrs('notional')}>Value</th><th scope="col" class="r"${glossaryAttrs('position')}>Share of floor</th>
      <th scope="col">Hedged</th><th scope="col">Strategy</th><th scope="col">Opened</th><th scope="col" class="r">Opening price</th>${marks ? '<th scope="col" class="r">Last close</th>' : ''}
      </tr></thead><tbody>${r.positions
        .map(positionRow)
        .map(
          (p) => `<tr><td><strong>${e(p.name)}</strong></td><td>${e(p.market)}</td><td class="r num">${e(p.value)}</td><td class="r num">${e(p.share)}</td>
          <td>${e(p.hedged)}</td><td>${p.href ? `<a class="name" href="${e(p.href)}">${e(p.strategy)}</a>` : `<strong>${e(p.strategy)}</strong>`}<span class="fr-sub">held by ${e(p.traders)}</span></td>
          <td class="num">${e(p.opened)}</td><td class="r num">${e(p.entry)}</td>${marks ? `<td class="r num">${e(p.mark)}</td>` : ''}</tr>`
        )
        .join('')}</tbody></table></div>`;
  }
}

customElements.define('floor-risk', FloorRiskPanel);
