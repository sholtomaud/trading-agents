import type { FloorDetail } from '../../../../contract/types.ts';
import { liveStore, store } from '../../app.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Api, type Loaded } from '../../services/api.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { fundPageView, type FloorRow, type FundPageData, type FundPageView, type Row } from '../../services/fund-page-view.ts';
import { glossaryAttrs } from '../../services/glossary.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { fundPagePart, unavailablePart } from '../../services/page-context.ts';
import { loadMessage } from '../../services/pool-view.ts';
import { connectionNotice } from '../connection-notice.ts';
import '../line-chart/line-chart.ts';
import type { LineChart } from '../line-chart/line-chart.ts';
import { messageHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import template from './fund-page.html?raw';
import style from './fund-page.css?raw';

const POLL_MS = 30_000;
const ok = <T>(r: Loaded<T>): T | null => (r.state === 'ok' ? r.data : null);

/**
 * The front page: how the fund is going, in one screen. What it is worth and why, what it spends, and each floor
 * with every agent on it. Everything behind these numbers is under Details.
 */
export class FundPage extends BaseComponent {
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private data: Omit<FundPageData, 'live'> | null = null;
  /** The parts already on the page, so a live price redraws only what it changed. */
  private shown: Record<string, string> = {};
  private readonly onStore = () => this.put('.notice', connectionNotice(store.getState()));
  private readonly onLive = () => this.render();

  constructor() {
    super(template, pool + style);
  }

  connected() {
    this.shown = {};
    store.addEventListener('change', this.onStore);
    liveStore.addEventListener('change', this.onLive);
    this.onStore();
    void this.load();
    this.timer = setInterval(() => void this.load(), POLL_MS);
  }

  disconnectedCallback() {
    store.removeEventListener('change', this.onStore);
    liveStore.removeEventListener('change', this.onLive);
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
  }

  private async load() {
    const [fund, treasury, owner, overnight] = await Promise.all([
      this.api.fund(), this.api.treasury(), this.api.owner(), this.api.overnight(),
    ]);
    if (fund.state !== 'ok') {
      // A page that already has numbers keeps them while the server is away; the notice says so.
      if (this.data && fund.state === 'offline') return;
      this.data = null;
      const m = loadMessage(fund.state === 'missing' ? 'starting' : fund.state, 'fund');
      this.put('.message', messageHtml(m));
      this.querySelector<HTMLElement>('.content')!.hidden = true;
      publishContext(this, 'fund', unavailablePart(m));
      return;
    }
    const details = await Promise.all(fund.data.floors.map((f) => this.api.floorDetail(f.id)));
    this.data = {
      fund: fund.data,
      details: details.map(ok).filter((d): d is FloorDetail => d !== null),
      treasury: ok(treasury),
      owner: ok(owner),
      overnight: ok(overnight),
    };
    this.put('.message', '');
    this.render();
  }

  /** Sets a part's markup if it changed. */
  private put(selector: string, html: string) {
    if (this.shown[selector] === html) return;
    this.shown[selector] = html;
    this.querySelector(selector)!.innerHTML = html;
  }

  private render() {
    if (!this.data || !this.isConnected) return;
    const v = fundPageView({ ...this.data, live: liveStore.getState().message });
    this.querySelector<HTMLElement>('.content')!.hidden = false;
    this.put('.worth', e(v.worth));
    this.put('.at', e(v.worthAt));
    this.put('.result', `<span class="${v.tone}">${e(v.result)}</span>`);
    this.put('.early', e(v.early ?? ''));
    this.put('.checks', v.checks
      .map((c) => `<div data-status="${e(c.status)}"><dt>${e(c.label)}</dt><dd>${e(c.text)}</dd></div>`)
      .join('') + '<div class="why"><a href="/details">Why, and what else to check →</a> <a href="/ceo/settings?form=start">Start again with new amounts →</a></div>');
    this.put('.sums', v.sums
      .map((s) => `<div><dt${glossaryAttrs(s.glossary)}>${e(s.label)}</dt><dd class="num ${s.tone}">${e(s.value)}</dd></div>`)
      .join(''));
    this.put('[data-testid="floors-note"]',
      `Best first. Profit and loss is to the last daily close, after trading fees${v.hasLive ? '; live prices move only the column that says so' : ''}.`);
    this.put('table', floorsHtml(v));
    this.put('[data-testid="lab"]', e(v.lab));
    this.put('[data-testid="spending"]', spendingHtml(v));
    this.renderChart(v);
    publishContext(this, 'fund', fundPagePart(v, this.data.fund.as_of));
  }

  private renderChart(v: FundPageView) {
    const key = JSON.stringify(v.chart);
    if (this.shown.chart === key) return;
    this.shown.chart = key;
    const chart = this.querySelector<LineChart>('line-chart')!;
    chart.hidden = v.chart === null;
    this.querySelector<HTMLElement>('.chart .none')!.hidden = v.chart !== null;
    if (v.chart) chart.data = v.chart;
  }
}

function cells(r: Row, live: string): string {
  return `<td class="r num">${e(r.worth)}</td><td class="r num ${r.tone}">${e(r.pnl)}</td><td class="r num ${r.tone}">${e(r.pct)}</td>${live}
    <td class="doing">${e(r.doing)}</td>`;
}

function floorHtml(f: FloorRow, hasLive: boolean): string {
  const live = hasLive ? `<td class="r num ${f.liveTone}">${e(f.live)}</td>` : '';
  return `<tbody data-floor="${e(f.id)}"><tr class="floor"><td><a href="${e(f.href)}">${e(f.name)}</a></td>${cells(f, live)}</tr>
    ${f.agents
      .map((a) => `<tr class="agent" data-agent="${e(a.id)}"><td class="name"><a href="${e(a.href)}">${e(a.name)}</a></td>${cells(a, hasLive ? '<td></td>' : '')}</tr>`)
      .join('')}</tbody>`;
}

function floorsHtml(v: FundPageView): string {
  return `<thead><tr><th scope="col"${glossaryAttrs('trader')}>Floor and agent</th><th scope="col" class="r"${glossaryAttrs('equity')}>Worth</th>
    <th scope="col" class="r" colspan="2"${glossaryAttrs('pnl')}>Profit or loss</th>${
      v.hasLive ? `<th scope="col" class="r"${glossaryAttrs('live_pnl')}>Since the close, live</th>` : ''
    }<th scope="col" class="doing"${glossaryAttrs('holdings')}>Holding</th></tr></thead>${v.floors.map((f) => floorHtml(f, v.hasLive)).join('')}`;
}

function spendingHtml(v: FundPageView): string {
  const s = v.spending;
  if (!s) return '<p class="none">Spending is unknown: the treasury is not running yet.</p>';
  const settings = '<a href="/ceo/settings?form=costs">Change costs →</a>';
  if (!s.lines.length) {
    return `<p>Nothing. No costs are entered, so the fund pays for nothing but its trading fees.</p>
      <p><a href="/ceo/settings?form=costs">Enter your costs and salary →</a></p>${s.fees ? `<p class="lead">${e(s.fees)}</p>` : ''}`;
  }
  const row = (label: string, monthly: string, last: string, cls = '') =>
    `<tr${cls}><td>${e(label)}</td><td class="r num">${e(monthly)}</td><td class="r num">${e(last)}</td></tr>`;
  return `<table class="costs" aria-label="Spending"><thead><tr><th scope="col"${glossaryAttrs('costs')}>Cost</th><th scope="col" class="r"${glossaryAttrs('costs')}>A month</th>
      <th scope="col" class="r"${glossaryAttrs('costs')}>Last 30 days</th></tr></thead>
    <tbody>${s.lines.map((l) => row(l.label, l.monthly, l.last30)).join('')}</tbody>
    <tfoot>${row('Total', s.monthly, s.last30)}</tfoot></table>
    ${s.fees ? `<p class="lead">${e(s.fees)}</p>` : ''}<p class="links">${settings} <a href="/ceo/treasury">Treasury →</a></p>`;
}

customElements.define('fund-page', FundPage);
