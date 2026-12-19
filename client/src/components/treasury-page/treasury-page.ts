import type { Treasury } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import { ceoMessage } from '../../services/ceo-view.ts';
import { escapeHtml as e, money, trend } from '../../services/format.ts';
import { glossaryAttrs } from '../../services/glossary.ts';
import { breakevenText, cashFlowSeries, costRatioText, costRows, reserveCoverage } from '../../services/treasury-view.ts';
import '../line-chart/line-chart.ts';
import type { LineChart } from '../line-chart/line-chart.ts';
import { messageHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import ceo from '../../styles/ceo.css?raw';
import template from './treasury-page.html?raw';
import style from './treasury-page.css?raw';

const POLL_MS = 30_000;

interface Stat {
  label: string;
  value: string;
  sub: string;
  basis: 'paper' | 'real' | null;
  glossary: string;
  tone?: string;
}

function statsHtml(stats: Stat[], prefix: string): string {
  return stats
    .map((s, i) => {
      const id = `${prefix}-${i}`;
      const badge = s.basis ? `<span class="badge ${s.basis}">${s.basis}</span>` : '';
      return `<div class="tile" role="group" aria-labelledby="${id}">
        <div class="head-row"><span class="label" id="${id}"${glossaryAttrs(s.glossary)}>${e(s.label)}</span>${badge}</div>
        <span class="value ${s.value === 'unknown' ? 'muted' : (s.tone ?? '')}">${e(s.value)}</span><span class="sub">${e(s.sub)}</span></div>`;
    })
    .join('');
}

/** The treasury (GET /api/treasury): real costs against paper income, the reserve and the cash flow. */
export class TreasuryPage extends BaseComponent {
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private last = '';

  constructor() {
    super(template, pool + ceo + style);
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
    const r = await this.api.treasury();
    const key = JSON.stringify(r);
    if (key === this.last) return;
    this.last = key;
    const content = this.querySelector<HTMLElement>('.content')!;
    const notice = this.querySelector('.notice')!;
    if (r.state !== 'ok') {
      content.hidden = true;
      notice.innerHTML = messageHtml(ceoMessage(r.state, 'treasury'));
      return;
    }
    notice.innerHTML = '';
    content.hidden = false;
    this.render(r.data);
  }

  private render(t: Treasury) {
    this.querySelector('.tr-paper-note')!.textContent = t.paper_note;
    const net = t.net_cash_flow_30d;
    this.querySelector('.tr-cash')!.innerHTML = statsHtml(
      [
        { label: 'Trading income', value: money(t.income_30d, { signed: true }), sub: 'what the strategies would have earned', basis: 'paper', glossary: 'trading_income', tone: trend(t.income_30d) },
        { label: 'Costs', value: money(t.costs_30d), sub: `${money(t.costs_monthly)} a month expected`, basis: 'real', glossary: 'costs' },
        { label: 'Net cash flow', value: money(net, { signed: true }), sub: 'income minus every cost', basis: 'paper', glossary: 'net_cash_flow', tone: trend(net) },
        { label: 'Cost ratio', value: costRatioText(t.cost_ratio), sub: 'annual costs ÷ NAV (expense ratio)', basis: 'paper', glossary: 'cost_ratio' },
        { label: 'Break-even return', value: breakevenText(t.breakeven_return_pct), sub: 'needed to cover costs', basis: 'paper', glossary: 'breakeven_return' },
      ],
      'tr-cash'
    );
    this.querySelector('.tr-solvency')!.innerHTML = statsHtml(
      [
        { label: 'NAV', value: money(t.nav), sub: 'fund equity after costs paid to date', basis: 'paper', glossary: 'nav' },
        { label: 'Liquid', value: money(t.liquid), sub: 'cash plus positions exitable within a day', basis: 'paper', glossary: 'liquid' },
        { label: 'Reserve required', value: money(t.reserve_required), sub: `${t.reserve_months} months of operating costs`, basis: 'real', glossary: 'reserve' },
      ],
      'tr-sol'
    );

    const c = reserveCoverage(t.liquid, t.reserve_required);
    const cov = this.querySelector<HTMLElement>('.coverage')!;
    cov.className = `panel coverage status-${c.status}`;
    cov.querySelector('.label')!.textContent = 'Reserve coverage';
    cov.querySelector('.status')!.textContent = { ok: 'Covered', warn: 'Thin margin', critical: 'Below reserve', unknown: 'Unknown' }[c.status];
    const bar = cov.querySelector<HTMLElement>('.bar')!;
    bar.setAttribute('aria-valuenow', String(c.fill));
    bar.setAttribute('aria-valuetext', c.text);
    bar.querySelector<HTMLElement>('.fill')!.style.width = `${(c.fill * 100).toFixed(1)}%`;
    cov.querySelector('.sub')!.textContent =
      c.ratio === null ? c.text : `${c.text}: ${money(t.liquid)} liquid (paper) against ${money(t.reserve_required)} required (real costs).`;

    const s = cashFlowSeries(t.cash_flow);
    const chart = this.querySelector<LineChart>('.tr-chart')!;
    const has = s.net.length >= 2;
    chart.hidden = !has;
    this.querySelector<HTMLElement>('.tr-chart-none')!.hidden = has;
    if (has) {
      chart.data = {
        label: 'Daily cash flow: income (paper), costs (real) and net',
        format: 'money',
        include: [0],
        height: 240,
        series: [
          { key: 'costs', label: 'Costs (real)', points: s.costs, tone: 'down' },
          { key: 'income', label: 'Trading income (paper)', points: s.income, tone: 'accent', dashed: true },
          { key: 'net', label: 'Net', points: s.net, tone: 'warn' },
        ],
      };
    }

    const rows = costRows(t.costs);
    this.querySelector('.tr-costs')!.innerHTML = rows.rows.length
      ? '<thead><tr><th scope="col">Kind</th><th scope="col">Cost</th><th scope="col" class="r">Monthly</th><th scope="col" class="r">Last 30 days</th><th scope="col">Source</th></tr></thead><tbody>' +
        rows.rows
          .map((r) => `<tr><td>${e(r.kind)}</td><td>${e(r.label)}</td><td class="r num">${e(r.monthly)}</td><td class="r num">${e(r.last30)}</td><td>${e(r.source)}</td></tr>`)
          .join('') +
        `</tbody><tfoot><tr><td colspan="2">Total</td><td class="r num">${e(rows.total.monthly)}</td><td class="r num">${e(rows.total.last30)}</td><td></td></tr></tfoot>`
      : '<tbody><tr><td class="none">No cost lines reported: costs are unknown, not zero. Set them in the [costs] section of the .ini.</td></tr></tbody>';
  }
}

customElements.define('treasury-page', TreasuryPage);
