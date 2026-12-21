import { BaseComponent } from '../../core/base-component.ts';
import { store } from '../../app.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { floorView, latestPrices, type FloorView } from '../../services/floor-view.ts';
import type { AppState } from '../../services/stream-client.ts';
import '../seed-tabs/seed-tabs.ts';
import template from './floor-page.html?raw';
import style from './floor-page.css?raw';

/**
 * The trading floor: each agent's state and next decision, intraday exposure marked to the live
 * prices, the advisory floor risk manager and the cash ledger. Re-rendered on every store change
 * and once a second (countdowns and price ages).
 */
export class FloorPage extends BaseComponent {
  private readonly onChange = () => this.render();
  private timer: ReturnType<typeof setInterval> | null = null;

  constructor() {
    super(template, style);
  }

  connected() {
    document.title = 'Seed trials: live positions · Trading Agents';
    store.addEventListener('change', this.onChange);
    this.timer = setInterval(() => this.render(), 1000);
    this.render();
  }

  disconnectedCallback() {
    store.removeEventListener('change', this.onChange);
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
  }

  private render() {
    const s: AppState = store.getState();
    const notice = this.querySelector('.notice')!;
    const content = this.querySelector<HTMLElement>('.content')!;
    if (s.serverId === null || s.floor === null) {
      notice.innerHTML =
        s.serverId === null
          ? `<div class="connecting">Connecting to the agent server…</div>`
          : `<div class="connecting">This server does not report a trading floor yet.</div>`;
      content.hidden = true;
      return;
    }
    notice.innerHTML = '';
    content.hidden = false;
    const v = floorView(s.floor, latestPrices(s.floor, s.prices, s.priceAt), Date.now(), s.status?.feed ?? null);
    const banner = this.querySelector<HTMLElement>('[data-testid="intraday"]')!;
    banner.textContent = v.banner.text;
    banner.classList.toggle('live', v.banner.live);
    this.querySelector('[data-testid="advisory"]')!.textContent = v.advisory;
    this.querySelector('.agents')!.innerHTML = agentsTable(v);
    this.querySelector('.stats')!.innerHTML = v.stats
      .map(
        (st, i) => `<div class="stat" role="group" aria-labelledby="floor-stat-${i}">
          <span class="label" id="floor-stat-${i}">${e(st.label)}</span>
          <span class="value ${st.tone === 'flat' ? '' : st.tone}">${e(st.value)}</span>
          <span class="sub">${e(st.sub)}</span>
        </div>`
      )
      .join('');
    this.querySelector('.gauges')!.innerHTML = v.risk
      .map((g, i) => {
        const id = `floor-gauge-${i}`;
        return `<div class="gauge">
          <div class="gauge-head"><span id="${id}">${e(g.label)}</span><strong class="num ${g.gauge.over ? 'down' : ''}">${e(g.value)}</strong></div>
          <div class="track" role="meter" aria-labelledby="${id}" aria-valuemin="0" aria-valuemax="1"
            aria-valuenow="${g.gauge.fraction.toFixed(3)}" aria-valuetext="${e(`${g.value}, ${g.limit}`)}">
            <div class="fill ${g.gauge.over ? 'over' : ''}" style="width:${(g.gauge.fraction * 100).toFixed(2)}%"></div>
            <div class="limit" style="left:${(g.gauge.limitAt * 100).toFixed(2)}%"></div>
          </div>
          <div class="gauge-foot"><span>${e(g.sub)}</span><span class="num">${e(g.limit)}</span></div>
        </div>`;
      })
      .join('');
    this.querySelector('.breaches')!.innerHTML = v.breaches.length
      ? `<h3>Breaches</h3><ul>${v.breaches
          .map(
            (b) => `<li><div><strong>${e(b.title)}</strong> <span class="num down">${e(b.value)}</span>
              <span class="since">since ${e(b.since)}</span></div><div class="msg">${e(b.message)}</div></li>`
          )
          .join('')}</ul>`
      : `<h3>Breaches</h3><p class="none">No limits breached.</p>`;
    this.querySelector('.ledger')!.innerHTML = ledgerTable(v);
  }
}

function agentsTable(v: FloorView): string {
  const rows = v.agents
    .map(
      (a) => `<tr data-trial="${e(a.id)}" aria-label="${e(a.name)}">
        <td data-label="Agent"><a href="/trials/${encodeURIComponent(a.id)}">${e(a.name)}</a><span class="sub">${e(a.engine)}</span></td>
        <td data-label="State"><span class="badge state-${a.state}" data-testid="state">${e(a.stateLabel)}</span></td>
        <td data-label="Position" class="wide"><span data-testid="position">${e(a.position)}</span><span class="sub">${e(a.waitingFor)}</span></td>
        <td data-label="Next decision" class="num"><span data-testid="next">${e(a.next)}</span><span class="sub">${e(a.nextAt)}</span></td>
        <td data-label="Exposure" class="r num"><span data-testid="exposure">${e(a.exposure)}</span><span class="sub">net ${e(a.net)}</span></td>
        <td data-label="Unrealised P&amp;L" class="r num"><span data-testid="unrealised" class="${a.unrealisedTone === 'flat' ? '' : a.unrealisedTone}">${e(a.unrealised)}</span><span class="sub">${e(a.unrealisedSince)}</span></td>
        <td data-label="Leverage" class="r num" data-testid="leverage">${e(a.leverage)}</td>
        <td data-label="Price age" class="r num" data-testid="price-age">${e(a.priceAge)}</td>
      </tr>`
    )
    .join('');
  return `<table aria-label="Agents">
    <thead><tr><th>Agent</th><th>State</th><th>Position</th><th>Next decision</th><th class="r">Exposure</th>
      <th class="r">Unrealised P&amp;L</th><th class="r">Leverage</th><th class="r">Price age</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

function ledgerTable(v: FloorView): string {
  const rows = v.ledger
    .map(
      (r) => `<tr class="${r.total ? 'total' : ''}" aria-label="${e(r.name)}">
        <td data-label="Trial">${e(r.name)}</td>
        <td data-label="Cash in" class="r num">${e(r.cashIn)}</td>
        <td data-label="Fees" class="r num">${e(r.fees)}</td>
        <td data-label="Realised" class="r num ${r.realisedTone === 'flat' ? '' : r.realisedTone}">${e(r.realised)}</td>
        <td data-label="Unrealised" class="r num ${r.unrealisedTone === 'flat' ? '' : r.unrealisedTone}">${e(r.unrealised)}</td>
        <td data-label="Funding" class="r num"${r.fundingNote ? ` title="${e(r.fundingNote)}"` : ''}>${e(r.funding)}</td>
        <td data-label="Equity (mark)" class="r num">${e(r.equity)}</td>
        <td data-label="Deployed" class="r num">${e(r.deployed)}</td>
        <td data-label="Cash" class="r num">${e(r.cash)}</td>
      </tr>`
    )
    .join('');
  const notes = v.ledger
    .filter((r) => !r.total)
    .map((r) => `<li><strong>${e(r.name)}:</strong> ${e(r.basis)}${r.fundingNote ? ` ${e(r.fundingNote)}` : ''}</li>`)
    .join('');
  return `<table aria-label="Cash ledger">
    <thead><tr><th>Trial</th><th class="r">Cash in</th><th class="r">Fees</th><th class="r">Realised</th>
      <th class="r">Unrealised</th><th class="r">Funding</th><th class="r">Equity (mark)</th><th class="r">Deployed</th><th class="r">Cash</th></tr></thead>
    <tbody>${rows}</tbody></table>
    <ul class="notes">${notes}</ul>`;
}

customElements.define('floor-page', FloorPage);
