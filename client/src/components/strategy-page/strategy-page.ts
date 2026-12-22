import type { DeskDetail, Strategy } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { strategyPart, unavailablePart } from '../../services/page-context.ts';
import { Api } from '../../services/api.ts';
import { deskFacts, deskLine, deskTrades } from '../../services/desk-view.ts';
import { escapeHtml as e, trend } from '../../services/format.ts';
import {
  MIN_DAYS_DEFAULT,
  STATUS_LABELS,
  discoveredBy,
  floorLabel,
  forwardDaysText,
  loadMessage,
  normalise,
  pctPoints,
  shareText,
} from '../../services/pool-view.ts';
import { familyLabel, sharpe } from '../../services/trainees-view.ts';
import { strategyTiles } from '../../services/page-views.ts';
import '../line-chart/line-chart.ts';
import type { LineChart, LineSeries } from '../line-chart/line-chart.ts';
import { link } from '../leaderboard-table/leaderboard-table.ts';
import { messageHtml, tilesHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import template from './strategy-page.html?raw';
import style from './strategy-page.css?raw';

const POLL_MS = 30_000;
const tone = (v: number | null) => trend(v, 0.005);
const fact = (dt: string, dd: string) => `<dt>${e(dt)}</dt><dd>${dd}</dd>`;

/** One strategy (GET /api/strategies/{id}): forward results, its frozen backtest and who holds it. */
export class StrategyPage extends BaseComponent {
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
    void this.loadDesk(id);
    const r = await this.api.strategy(id);
    const key = JSON.stringify(r);
    if (key === this.last) return;
    this.last = key;
    if (r.state !== 'ok') {
      const m = loadMessage(r.state, 'strategy', id);
      document.title = `${m.title} · Trading Agents`;
      this.querySelector('h1')!.textContent = r.state === 'missing' ? m.title : id;
      this.querySelector('[data-testid="subtitle"]')!.textContent = '';
      this.querySelector('.notice')!.innerHTML = messageHtml(m);
      publishContext(this, 'strategy', unavailablePart(m));
      this.querySelector<HTMLElement>('.content')!.hidden = true;
      return;
    }
    this.querySelector('.notice')!.innerHTML = '';
    this.querySelector<HTMLElement>('.content')!.hidden = false;
    this.render(r.data);
    publishContext(this, 'strategy', strategyPart(r.data));
  }

  /** The live desk's view, shown only when the desk runs this strategy. */
  private async loadDesk(id: string) {
    const d = await this.api.deskStrategy(id).catch(() => undefined);
    if (d === undefined || !this.isConnected) return; // no answer: keep what is shown
    this.querySelector<HTMLElement>('.sg-desk')!.hidden = d === null;
    if (d) this.renderDesk(d);
  }

  private renderDesk(d: DeskDetail) {
    this.querySelector('[data-testid="desk-line"]')!.textContent = deskLine(d);
    this.querySelector('.sg-desk-facts')!.innerHTML = deskFacts(d).map((f) => fact(f.label, e(f.value))).join('');
    const trades = deskTrades(d);
    this.querySelector('.sg-desk-trades')!.innerHTML = trades.length
      ? '<thead><tr><th scope="col">Side</th><th scope="col">Symbols</th><th scope="col">Entry</th><th scope="col">Exit</th><th scope="col" class="r">P&amp;L</th></tr></thead><tbody>' +
        trades
          .map((t) => `<tr><td>${e(t.side)}</td><td>${e(t.symbol)}</td><td class="num">${e(t.entry)}</td><td class="num">${e(t.exit)}</td><td class="r num ${t.tone}">${e(t.pnl)}</td></tr>`)
          .join('') +
        '</tbody>'
      : '<tbody><tr><td class="none">No trades yet: its rules have not called for one.</td></tr></tbody>';
  }

  private render(s: Strategy) {
    document.title = `${s.name} · Strategies · Trading Agents`;
    this.querySelector('h1')!.innerHTML =
      `${e(s.name)} <span class="status ${e(s.status)}" data-testid="status">${e(STATUS_LABELS[s.status] ?? s.status)}</span>`;
    this.querySelector('[data-testid="subtitle"]')!.textContent =
      `${floorLabel(s.floor)} floor · ${familyLabel(s.family)} · ${s.symbols.join(', ')} · frozen ${s.frozen_on}`;

    const banner = this.querySelector<HTMLElement>('.sg-banner')!;
    banner.classList.toggle('warn', s.status !== 'active');
    banner.textContent =
      s.status === 'warming_up'
        ? `Warming up: ${forwardDaysText(s, MIN_DAYS_DEFAULT)}. It is not ranked until it has ${MIN_DAYS_DEFAULT} forward days.`
        : s.status === 'probation'
          ? 'On probation: its forward drawdown passed the floor limit or it trailed buy-and-hold for 30 days, so traders dropped it.'
          : s.status === 'retired'
            ? 'Retired after three probations. It stays listed so its record is not lost.'
            : `Rank ${s.rank ?? '—'} on the ${floorLabel(s.floor)} floor, on forward results.`;

    const f = s.forward;
    this.querySelector('.sg-tiles')!.innerHTML = tilesHtml(strategyTiles(s), 'sg-tile');

    const series: LineSeries[] = [];
    if (s.benchmark && s.benchmark.equity.length >= 2) {
      series.push({ key: 'benchmark', label: s.benchmark.name, points: normalise(s.benchmark.equity), tone: 'muted', dashed: true });
    }
    const eq = normalise(s.equity);
    if (eq.length >= 2) series.push({ key: 'equity', label: 'Forward equity', points: eq, tone: 'accent' });
    const chart = this.querySelector<LineChart>('.sg-chart')!;
    const has = eq.length >= 2;
    chart.hidden = !has;
    this.querySelector<HTMLElement>('.sg-chart-none')!.hidden = has;
    if (has) chart.data = { label: `${s.name}: forward equity against buy-and-hold`, series, format: 'percent', include: [0] };

    const b = s.backtest;
    this.querySelector('.sg-bt')!.innerHTML =
      fact('Window', e(b.window_start && b.window_end ? `${b.window_start} to ${b.window_end}` : '—')) +
      fact('Sharpe', e(sharpe(b.sharpe))) +
      fact('Return', e(pctPoints(b.return_pct))) +
      fact('Trades', e(b.trades === null ? '—' : String(b.trades))) +
      fact('Deflated Sharpe', e(b.deflated_sharpe === null ? '—' : b.deflated_sharpe.toFixed(2))) +
      fact('Variants tried', e(b.n_trials === null ? '—' : b.n_trials.toLocaleString('en-US')));

    const params = Object.entries(s.params);
    this.querySelector('.sg-def')!.innerHTML =
      fact('Floor', `<a href="/floors/${encodeURIComponent(s.floor)}">${e(floorLabel(s.floor))}</a>`) +
      fact('Source', e(s.source === 'seed' ? 'Seed (velez-agent candidate)' : 'Lab graduate')) +
      fact('Discovered by', link(discoveredBy(s, s.trial_id))) +
      (s.trial_id ? fact('Trial', `<a href="/trials/${encodeURIComponent(s.trial_id)}">${e(s.trial_id)}</a>`) : '') +
      fact('Symbols', e(s.symbols.join(', '))) +
      fact('Frozen on', e(s.frozen_on)) +
      fact('Forward start', e(s.forward_start)) +
      fact('Parameters', params.length
        ? `<ul class="params">${params.map(([k, v]) => `<li><code>${e(k)}</code> ${e(typeof v === 'string' ? v : JSON.stringify(v))}</li>`).join('')}</ul>`
        : e(s.params_summary || '—')) +
      fact('Code hash', s.code_hash ? `<code data-testid="code-hash">${e(s.code_hash)}</code>` : '—');

    const held = this.querySelector('.sg-held')!;
    held.innerHTML = s.held_by.length
      ? '<thead><tr><th scope="col">Trader</th><th scope="col" class="r">Share of its capital</th></tr></thead><tbody>' +
        s.held_by
          .map((t) => `<tr><td><a class="name" href="/traders/${encodeURIComponent(t.id)}">${e(t.name)}</a></td><td class="r num">${e(shareText(t.weight))}</td></tr>`)
          .join('') +
        '</tbody>'
      : '<tbody><tr><td class="none">No trader holds it now.</td></tr></tbody>';
  }
}

customElements.define('strategy-page', StrategyPage);
