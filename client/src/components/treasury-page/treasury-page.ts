import type { Treasury } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { treasuryPart, unavailablePart } from '../../services/page-context.ts';
import { Api } from '../../services/api.ts';
import { ceoMessage } from '../../services/ceo-view.ts';
import { escapeHtml as e, money } from '../../services/format.ts';
import { glossaryAttrs } from '../../services/glossary.ts';
import { cashFlowSeries, costRows, reserveCoverage } from '../../services/treasury-view.ts';
import '../line-chart/line-chart.ts';
import type { LineChart } from '../line-chart/line-chart.ts';
import { settingsLinks } from '../../services/settings-form.ts';
import { messageHtml } from '../pool-markup.ts';
import { treasuryCashStats, treasurySolvencyStats } from '../../services/page-views.ts';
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
      const m = ceoMessage(r.state, 'treasury');
      notice.innerHTML = messageHtml(m);
      publishContext(this, 'treasury', unavailablePart(m));
      return;
    }
    notice.innerHTML = '';
    content.hidden = false;
    this.render(r.data);
    publishContext(this, 'treasury', treasuryPart(r.data));
  }

  private render(t: Treasury) {
    this.querySelector('.tr-paper-note')!.innerHTML = settingsLinks(t.paper_note);
    this.querySelector('.tr-cash')!.innerHTML = statsHtml(treasuryCashStats(t), 'tr-cash');
    this.querySelector('.tr-solvency')!.innerHTML = statsHtml(treasurySolvencyStats(t), 'tr-sol');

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
      : '<tbody><tr><td class="none">No cost lines reported: costs are unknown, not zero. Enter them in <a href="/ceo/settings?form=costs">Settings</a>.</td></tr></tbody>';
  }
}

customElements.define('treasury-page', TreasuryPage);
