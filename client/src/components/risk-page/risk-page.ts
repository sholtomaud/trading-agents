import type { Trial } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { store } from '../../app.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { riskPart } from '../../services/page-context.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { markedToLine } from '../../services/home-view.ts';
import { drawdownSeries, exposure } from '../../services/risk.ts';
import { riskKpis, trialRiskStats } from '../../services/risk-view.ts';
import { engineLabel } from '../../services/trial-metrics.ts';
import type { AppState } from '../../services/stream-client.ts';
import '../kpi-row/kpi-row.ts';
import '../line-chart/line-chart.ts';
import '../exposure-bar/exposure-bar.ts';
import type { KpiRow } from '../kpi-row/kpi-row.ts';
import type { LineChart } from '../line-chart/line-chart.ts';
import type { ExposureBar } from '../exposure-bar/exposure-bar.ts';
import '../seed-tabs/seed-tabs.ts';
import template from './risk-page.html?raw';
import style from './risk-page.css?raw';

const HOURGLASS = `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 2h12M6 22h12M7 2v4l5 6-5 6v4M17 2v4l-5 6 5 6v4"/></svg>`;

/** Drawdown, exposure, fees and funding, per trial and across them, from the stream store. */
export class RiskPage extends BaseComponent {
  private readonly onChange = () => this.render(store.getState());
  private last: unknown[] = [];

  constructor() {
    super(template, style);
  }

  connected() {
    document.title = 'Seed trials: risk · Trading Agents';
    store.addEventListener('change', this.onChange);
    this.last = [];
    this.render(store.getState());
  }

  disconnectedCallback() {
    store.removeEventListener('change', this.onChange);
  }

  private render(s: AppState) {
    const deps = [s.trials, s.serverId];
    if (deps.every((d, i) => d === this.last[i])) return;
    this.last = deps;
    const loaded = s.serverId !== null;
    const marked = markedToLine(s.trials);
    this.querySelector('[data-testid="subtitle"]')!.textContent =
      'From the daily marks and open positions' + (marked ? ` · ${marked.replace(/^paper trials /, '')}` : '');
    this.querySelector('.notice')!.innerHTML = loaded ? '' : `<div class="connecting">Connecting to the agent server…</div>`;
    const content = this.querySelector<HTMLElement>('.content')!;
    content.hidden = !loaded;
    if (!loaded) return;
    this.querySelector<KpiRow>('kpi-row')!.items = riskKpis(s.trials);
    publishContext(this, 'risk', riskPart(s.trials));
    const box = this.querySelector('.trials')!;
    box.replaceChildren(...s.trials.map((t) => this.trialPanel(t)));
  }

  private trialPanel(t: Trial): HTMLElement {
    const article = document.createElement('article');
    article.className = 'panel';
    const titleId = `risk-${t.id}`;
    article.setAttribute('aria-labelledby', titleId);
    const stats = trialRiskStats(t);
    const head = `<div class="head">
        <h3 id="${titleId}"><a href="/trials/${encodeURIComponent(t.id)}">${e(t.name)}</a></h3>
        <span class="badge">${e(engineLabel(t.engine))}</span>
      </div>`;
    if (!stats) {
      article.innerHTML = `${head}<div class="empty waiting">${HOURGLASS}<strong>Waiting for the first full day</strong>
        <span>Drawdown and exposure start with the first complete day after ${e(t.trial_start)}.</span></div>`;
      return article;
    }
    article.innerHTML = `${head}
      <div class="stats num">${stats
        .map((st, i) => {
          const id = `${titleId}-${i}`;
          return `<div class="stat" role="group" aria-labelledby="${id}">
            <span class="label" id="${id}">${e(st.label)}</span>
            <span class="value">${e(st.value)}</span>
            <span class="sub">${e(st.sub)}</span>
          </div>`;
        })
        .join('')}</div>
      <div><div class="meter-title" aria-hidden="true">Notional against equity</div><exposure-bar></exposure-bar></div>
      <div><div class="chart-title" aria-hidden="true">Drawdown</div><line-chart></line-chart></div>`;
    article.querySelector<ExposureBar>('exposure-bar')!.ratio = exposure(t).ratio;
    article.querySelector<LineChart>('line-chart')!.data = {
      label: `Drawdown of ${t.name}`,
      format: 'percent',
      height: 150,
      area: true,
      include: [0, -0.01],
      legend: false,
      series: [{ key: 'drawdown', label: 'Drawdown', points: drawdownSeries(t.equity), tone: 'down' }],
    };
    return article;
  }
}

customElements.define('risk-page', RiskPage);
