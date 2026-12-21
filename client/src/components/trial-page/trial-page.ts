import type { Candidate, Trial } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { store } from '../../app.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { trialPart } from '../../services/page-context.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { engineLabel, hasResults, pnl } from '../../services/trial-metrics.ts';
import { candidateConfig, candidateDetails, tradeRows, trialKpis } from '../../services/trial-view.ts';
import type { AppState } from '../../services/stream-client.ts';
import '../kpi-row/kpi-row.ts';
import '../line-chart/line-chart.ts';
import '../trades-table/trades-table.ts';
import type { KpiRow } from '../kpi-row/kpi-row.ts';
import type { LineChart } from '../line-chart/line-chart.ts';
import type { TradesTable } from '../trades-table/trades-table.ts';
import template from './trial-page.html?raw';
import style from './trial-page.css?raw';

const WARNING = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3 2 21h20L12 3zM12 10v5M12 18h.01"/></svg>`;
const HOURGLASS = `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 2h12M6 22h12M7 2v4l5 6-5 6v4M17 2v4l-5 6 5 6v4"/></svg>`;

let candidates: Promise<Candidate[]> | null = null;

const pairs = (rows: [string, string][]) =>
  rows.map(([k, v]) => `<div><dt>${e(k)}</dt><dd>${e(v)}</dd></div>`).join('');

/** One trial: KPIs, equity against BTC, trades, candidate details and caveat. */
export class TrialPage extends BaseComponent {
  /** Set by the router. */
  params: Record<string, string> = {};
  private readonly api = new Api(document.baseURI);
  private readonly onChange = () => this.render(store.getState());
  private lastTrial: Trial | null | undefined = undefined;
  private tradesKey = '';
  private candidate: Candidate | null = null;

  constructor() {
    super(template, style);
  }

  connected() {
    store.addEventListener('change', this.onChange);
    this.lastTrial = undefined;
    this.render(store.getState());
    candidates ??= this.api.candidates().catch(() => {
      candidates = null;
      return [];
    });
    candidates.then((list) => {
      this.candidate = list.find((c) => c.id === this.params.id) ?? null;
      if (this.lastTrial) this.renderCandidate(this.lastTrial);
    });
  }

  disconnectedCallback() {
    store.removeEventListener('change', this.onChange);
  }

  private render(s: AppState) {
    const id = this.params.id ?? '';
    const trial = s.trials.find((t) => t.id === id) ?? null;
    const loaded = s.serverId !== null;
    if (trial === this.lastTrial && (trial || !loaded)) return;
    this.lastTrial = trial;

    const h1 = this.querySelector('h1')!;
    const notice = this.querySelector('.notice')!;
    const content = this.querySelector<HTMLElement>('.content')!;
    const subtitle = this.querySelector('[data-testid="subtitle"]')!;
    const badges = this.querySelector('.badges')!;

    if (!trial) {
      content.hidden = true;
      badges.innerHTML = '';
      if (!loaded) {
        h1.textContent = id;
        subtitle.textContent = 'Connecting to the agent server…';
        notice.innerHTML = '';
      } else {
        h1.textContent = 'Trial not found';
        subtitle.textContent = `There is no trial called “${id}”.`;
        notice.innerHTML = `<a href="/trials">All trials</a>`;
      }
      document.title = `${h1.textContent} · Trading Agents`;
      publishContext(this, 'trial', loaded ? { title: 'Trial not found', notes: [`There is no trial called “${id}”.`] } : {});
      return;
    }

    document.title = `${trial.name} · Trading Agents`;
    h1.textContent = trial.name;
    subtitle.textContent = `${engineLabel(trial.engine)} · ${trial.bar ? `${trial.bar} bars` : 'daily marks'} · paper trial since ${trial.trial_start}`;
    const b = [`<span class="badge${trial.status === 'halted' ? ' down' : ''}">${e(trial.status)}</span>`];
    if (trial.estimated) b.push('<span class="badge warn" data-testid="estimated">estimated funding</span>');
    badges.innerHTML = b.join('');
    notice.innerHTML = '';
    content.hidden = false;

    this.querySelector('.caveat-slot')!.innerHTML = trial.caveat
      ? `<p class="caveat" role="note" aria-label="Caveat">${WARNING}<span>${e(trial.caveat)}</span></p>`
      : '';
    this.querySelector<KpiRow>('kpi-row')!.items = trialKpis(trial);
    this.renderChart(trial);
    this.loadTrades(trial);
    this.renderCandidate(trial);
    publishContext(this, 'trial', trialPart(trial));
  }

  private renderChart(t: Trial) {
    const slot = this.querySelector('.chart-slot')!;
    if (!hasResults(t)) {
      slot.innerHTML = `<div class="empty">${HOURGLASS}<strong>Waiting for the first full day</strong>
        <span>Started ${e(t.trial_start)}. The chart starts once Binance publishes a complete day after the freeze.</span></div>`;
      return;
    }
    let chart = slot.querySelector<LineChart>('line-chart');
    if (!chart) {
      slot.replaceChildren((chart = document.createElement('line-chart') as LineChart));
    }
    const bench = t.benchmark;
    chart.data = {
      label: `Equity against ${bench?.name ?? 'no benchmark'}`,
      format: 'money',
      height: 280,
      series: [
        ...(bench ? [{ key: 'benchmark', label: bench.name, points: bench.equity, tone: 'muted' as const, dashed: true }] : []),
        { key: 'equity', label: t.name, points: t.equity, tone: pnl(t) < 0 ? ('down' as const) : ('up' as const) },
      ],
    };
  }

  private loadTrades(t: Trial) {
    const key = `${t.id}:${t.trade_count}:${t.open_positions.length}:${t.equity.length}`;
    if (key === this.tradesKey) return;
    this.tradesKey = key;
    const table = this.querySelector<TradesTable>('trades-table')!;
    this.api.trades(t.id).then(
      (trades) => {
        if (this.tradesKey === key) table.rows = tradeRows(trades ?? []);
      },
      (err: Error) => {
        if (this.tradesKey === key) table.error = err.message;
      }
    );
  }

  private renderCandidate(t: Trial) {
    this.querySelector('.why')!.textContent = this.candidate?.why ?? t.why;
    this.querySelector('.details')!.innerHTML = pairs(candidateDetails(t));
    const config = this.querySelector<HTMLElement>('.config')!;
    const rows = this.candidate ? candidateConfig(this.candidate) : [];
    config.hidden = rows.length === 0;
    config.querySelector('dl')!.innerHTML = pairs(rows);
  }
}

customElements.define('trial-page', TrialPage);
