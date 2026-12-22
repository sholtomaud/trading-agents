import type { FloorDetail, TraderSummary } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { floorDetailPart, floorRiskPart, riskCallsPart, unavailablePart } from '../../services/page-context.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e, money, trend } from '../../services/format.ts';
import {
  MIN_DAYS_DEFAULT,
  holdingsText,
  loadMessage,
  pctPoints,
  shareText,
  sortStrategies,
  styleLabel,
} from '../../services/pool-view.ts';
import { floorTiles } from '../../services/page-views.ts';
import '../floor-risk/floor-risk.ts';
import '../risk-calls/risk-calls.ts';
import '../line-chart/line-chart.ts';
import '../leaderboard-table/leaderboard-table.ts';
import type { FloorRiskPanel } from '../floor-risk/floor-risk.ts';
import type { RiskCallsPanel } from '../risk-calls/risk-calls.ts';
import type { LineChart } from '../line-chart/line-chart.ts';
import type { LeaderboardTable } from '../leaderboard-table/leaderboard-table.ts';
import { messageHtml, tilesHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import template from './floor-detail-page.html?raw';
import style from './floor-detail-page.css?raw';

const POLL_MS = 30_000;
const tone = (v: number | null) => trend(v, 0.005);

/** One floor (GET /api/floors/{id}): KPIs, equity, its strategy leaderboard, traders and supervisor. */
export class FloorDetailPage extends BaseComponent {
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
    const [r, risk, calls] = await Promise.all([this.api.floorDetail(id), this.api.floorRisk(id), this.api.floorRiskCalls(id)]);
    const key = JSON.stringify([r, risk, calls]);
    if (key === this.last) return;
    this.last = key;
    if (r.state !== 'ok') {
      const m = loadMessage(r.state, 'floor', id);
      document.title = `${m.title} · Trading Agents`;
      this.querySelector('h1')!.textContent = r.state === 'missing' ? m.title : 'Floor';
      this.querySelector('[data-testid="subtitle"]')!.textContent = '';
      this.querySelector('.notice')!.innerHTML = messageHtml(m);
      publishContext(this, 'floor', unavailablePart(m));
      this.querySelector<HTMLElement>('.content')!.hidden = true;
      return;
    }
    this.querySelector('.notice')!.innerHTML = '';
    this.querySelector<HTMLElement>('.content')!.hidden = false;
    this.render(r.data);
    this.querySelector<FloorRiskPanel>('floor-risk')!.data = risk;
    this.querySelector<RiskCallsPanel>('risk-calls')!.data = calls;
    publishContext(this, 'floor', floorDetailPart(r.data));
    if (risk.state === 'ok') publishContext(this, 'floor-risk', floorRiskPart(risk.data));
    if (calls.state === 'ok') publishContext(this, 'risk-calls', riskCallsPart(calls.data));
  }

  private render(f: FloorDetail) {
    document.title = `${f.name} · Trading Agents`;
    this.querySelector('h1')!.textContent = f.name;
    this.querySelector('[data-testid="subtitle"]')!.textContent =
      `${f.rank === null ? 'Unranked' : `Rank ${f.rank} among floors`} · ${f.description}`;
    const ret = f.forward.return_pct;
    this.querySelector('.floor-tiles')!.innerHTML = tilesHtml(floorTiles(f), 'fd-tile');

    const chart = this.querySelector<LineChart>('.fd-equity')!;
    const has = f.equity.length >= 2;
    chart.hidden = !has;
    this.querySelector<HTMLElement>('.fd-equity-none')!.hidden = has;
    if (has) {
      chart.data = {
        label: `${f.name} floor equity, forward paper`,
        series: [{ key: 'equity', label: 'Floor equity', points: f.equity, tone: 'accent' }],
        format: 'money',
        include: [f.capital],
      };
    }

    this.querySelector('.fd-pool-lead')!.textContent =
      `Every strategy this floor's traders can pick from. Ranked on forward Sharpe once a strategy has ${MIN_DAYS_DEFAULT} forward days; until then it is warming up and unranked.`;
    this.querySelector<LeaderboardTable>('.fd-pool')!.data = {
      label: `${f.name} strategy leaderboard`,
      strategies: sortStrategies(f.leaderboard),
      minDays: MIN_DAYS_DEFAULT,
      columns: 'full',
      showFloor: false,
      empty: 'The pool is empty: no strategy has joined this floor yet.',
    };

    this.renderTraders(f.traders_list);

    const s = f.supervisor;
    this.querySelector('.fd-sup')!.innerHTML =
      `<dt>Rule</dt><dd data-testid="supervisor-rule">${e(s.rule)}</dd>` +
      `<dt>Last rebalance</dt><dd>${e(s.last_rebalance ?? 'not yet')}</dd>` +
      `<dt>Next rebalance</dt><dd>${e(s.next_rebalance ?? '—')}</dd>`;
  }

  private renderTraders(traders: TraderSummary[]) {
    const table = this.querySelector('.fd-traders')!;
    if (!traders.length) {
      table.innerHTML = '<tbody><tr><td class="none">No traders on this floor yet.</td></tr></tbody>';
      return;
    }
    table.innerHTML =
      '<thead><tr><th scope="col">Trader</th><th scope="col">Style</th><th scope="col" class="r">Capital</th><th scope="col" class="r">Share</th>' +
      '<th scope="col" class="r">Equity now</th><th scope="col" class="r">Forward return</th><th scope="col">Holdings</th></tr></thead><tbody>' +
      traders
        .map(
          (t) =>
            `<tr data-id="${e(t.id)}"><td><a class="name" href="/traders/${encodeURIComponent(t.id)}">${e(t.name)}</a></td>` +
            `<td>${e(styleLabel(t.style))}<span class="style-desc">${e(t.style_description)}</span></td>` +
            `<td class="r num">${e(money(t.capital))}</td><td class="r num">${e(shareText(t.capital_share))}</td>` +
            `<td class="r num">${e(money(t.equity_now))}</td><td class="r num ${tone(t.forward.return_pct)}">${e(pctPoints(t.forward.return_pct))}</td>` +
            `<td class="holdings">${e(holdingsText(t.holdings))}</td></tr>`
        )
        .join('') +
      '</tbody>';
  }
}

customElements.define('floor-detail-page', FloorDetailPage);
