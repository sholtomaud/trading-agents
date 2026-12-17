import type { Holding, Trader } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e, money, trend } from '../../services/format.ts';
import { ddText, floorLabel, holdingsText, loadMessage, pctPoints, shareText, styleLabel } from '../../services/pool-view.ts';
import { sharpe } from '../../services/trainees-view.ts';
import '../line-chart/line-chart.ts';
import type { LineChart } from '../line-chart/line-chart.ts';
import { messageHtml, tilesHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import template from './trader-page.html?raw';
import style from './trader-page.css?raw';

const POLL_MS = 30_000;
const tone = (v: number | null) => trend(v, 0.005);
const strategyLink = (h: Holding) =>
  `<a class="name" href="/strategies/${encodeURIComponent(h.strategy_id)}">${e(h.strategy_name)}</a>`;

/** One trader (GET /api/traders/{id}): its style, capital, equity, holdings and rebalances. */
export class TraderPage extends BaseComponent {
  /** Set by the router. */
  params: Record<string, string> = {};
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private last = '';

  constructor() {
    super(template, pool + style);
  }

  connected() {
    this.last = '';
    void this.load();
    this.timer = setInterval(() => void this.load(), POLL_MS);
  }

  disconnectedCallback() {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
  }

  private async load() {
    const id = this.params.id ?? '';
    const r = await this.api.trader(id);
    const key = JSON.stringify(r);
    if (key === this.last) return;
    this.last = key;
    if (r.state !== 'ok') {
      const m = loadMessage(r.state, 'trader', id);
      document.title = `${m.title} · Trading Agents`;
      this.querySelector('h1')!.textContent = r.state === 'missing' ? m.title : id;
      this.querySelector('[data-testid="subtitle"]')!.textContent = '';
      this.querySelector('.notice')!.innerHTML = messageHtml(m);
      this.querySelector<HTMLElement>('.content')!.hidden = true;
      return;
    }
    this.querySelector('.notice')!.innerHTML = '';
    this.querySelector<HTMLElement>('.content')!.hidden = false;
    this.render(r.data);
  }

  private render(t: Trader) {
    document.title = `${t.name} · Traders · Trading Agents`;
    this.querySelector('h1')!.textContent = t.name;
    this.querySelector('[data-testid="subtitle"]')!.innerHTML =
      `<a href="/floors/${encodeURIComponent(t.floor)}">${e(floorLabel(t.floor))} floor</a> · trader`;
    this.querySelector('.tp-style')!.innerHTML = `<strong>Style: ${e(styleLabel(t.style))}.</strong> ${e(t.style_description)}`;
    const f = t.forward;
    this.querySelector('.tp-tiles')!.innerHTML = tilesHtml(
      [
        { label: 'Capital', value: money(t.capital), sub: 'paper capital from the floor supervisor' },
        { label: 'Share of floor', value: shareText(t.capital_share), sub: "of the floor's capital" },
        { label: 'Equity now', value: money(t.equity_now), sub: `${f.days} forward days` },
        { label: 'Forward return', value: pctPoints(f.return_pct), sub: 'after full costs', tone: tone(f.return_pct) },
        { label: 'Sharpe', value: sharpe(f.sharpe), sub: 'forward, annualised' },
        { label: 'Max drawdown', value: ddText(f.max_drawdown), sub: 'largest fall from a peak' },
      ],
      'tp-tile'
    );

    const chart = this.querySelector<LineChart>('.tp-chart')!;
    const has = t.equity.length >= 2;
    chart.hidden = !has;
    this.querySelector<HTMLElement>('.tp-chart-none')!.hidden = has;
    if (has) {
      chart.data = {
        label: `${t.name}: trader equity, forward paper`,
        series: [{ key: 'equity', label: 'Trader equity', points: t.equity, tone: 'accent' }],
        format: 'money',
      };
    }

    this.querySelector('.tp-hold')!.innerHTML = t.holdings.length
      ? '<thead><tr><th scope="col">Strategy</th><th scope="col" class="r">Weight</th></tr></thead><tbody>' +
        t.holdings.map((h) => `<tr><td>${strategyLink(h)}</td><td class="r num">${e(shareText(h.weight))}</td></tr>`).join('') +
        '</tbody>'
      : '<tbody><tr><td class="none">In cash: it holds no strategy now.</td></tr></tbody>';

    this.querySelector('.tp-reb')!.innerHTML = t.rebalances.length
      ? '<thead><tr><th scope="col">Date</th><th scope="col">New weights</th><th scope="col">Why</th></tr></thead><tbody>' +
        t.rebalances
          .map((r) => `<tr><td class="num">${e(r.date)}</td><td>${e(holdingsText(r.holdings))}</td><td class="reason">${e(r.reason)}</td></tr>`)
          .join('') +
        '</tbody>'
      : '<tbody><tr><td class="none">No rebalance yet.</td></tr></tbody>';
  }
}

customElements.define('trader-page', TraderPage);
