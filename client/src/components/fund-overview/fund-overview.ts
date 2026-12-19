import type { FloorSummary, Fund } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e, money, trend } from '../../services/format.ts';
import {
  MIN_DAYS_DEFAULT,
  curveSeries,
  ddText,
  gateRows,
  labPulseItems,
  loadMessage,
  pctPoints,
  ppText,
  rankFloors,
} from '../../services/pool-view.ts';
import { sharpe } from '../../services/trainees-view.ts';
import '../line-chart/line-chart.ts';
import '../leaderboard-table/leaderboard-table.ts';
import '../trial-sparkline/trial-sparkline.ts';
import type { LineChart } from '../line-chart/line-chart.ts';
import type { LeaderboardTable } from '../leaderboard-table/leaderboard-table.ts';
import type { TrialSparkline } from '../trial-sparkline/trial-sparkline.ts';
import { messageHtml, tilesHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import template from './fund-overview.html?raw';
import style from './fund-overview.css?raw';

const POLL_MS = 30_000;
const tone = (v: number | null) => trend(v, 0.005);

/**
 * The fund at a glance (GET /api/fund): floors ranked side by side, their curves on one chart, the
 * top five strategies across floors, the lab's pulse and the gate settings the bots chose.
 */
export class FundOverview extends BaseComponent {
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
    const r = await this.api.fund();
    const key = JSON.stringify(r);
    if (key === this.last) return;
    this.last = key;
    const body = this.querySelector<HTMLElement>('.fo-body')!;
    const message = this.querySelector('.fo-message')!;
    if (r.state !== 'ok') {
      body.hidden = true;
      message.innerHTML = messageHtml(loadMessage(r.state === 'missing' ? 'starting' : r.state, 'fund'));
      return;
    }
    message.innerHTML = '';
    body.hidden = false;
    this.render(r.data);
  }

  private render(f: Fund) {
    const ret = f.forward.return_pct;
    this.querySelector('.fo-tiles')!.innerHTML = tilesHtml(
      [
        { label: 'Fund equity', value: money(f.equity_now), sub: `on ${money(f.capital)} paper capital`, glossary: 'equity' },
        { label: 'Forward return', value: pctPoints(ret), sub: f.as_of ? `to the close of ${f.as_of.slice(0, 10)}` : 'no complete day yet', tone: tone(ret), glossary: 'forward_return' },
        { label: 'Forward Sharpe', value: sharpe(f.forward.sharpe), sub: `annualised, ${f.forward.days} forward days`, glossary: 'sharpe' },
        { label: 'Max drawdown', value: ddText(f.forward.max_drawdown), sub: 'largest fall from a peak', glossary: 'max_drawdown' },
        { label: 'vs buy & hold', value: ppText(f.forward.vs_benchmark_pct), sub: 'same days, same costs', tone: tone(f.forward.vs_benchmark_pct), glossary: 'vs_benchmark' },
      ],
      'fo-tile'
    );
    this.renderFloors(rankFloors(f.floors));

    const series = curveSeries(f.curves).filter((s) => s.points.length >= 2);
    const chart = this.querySelector<LineChart>('.fo-chart')!;
    chart.hidden = series.length === 0;
    this.querySelector<HTMLElement>('.fo-chart-none')!.hidden = series.length > 0;
    if (series.length) {
      chart.data = { label: 'Floors compared: change since start', series, format: 'percent', include: [0], height: 240 };
    }

    this.querySelector<LeaderboardTable>('.fo-top')!.data = {
      label: 'Top strategies across floors',
      strategies: f.top_strategies.slice(0, 5),
      minDays: MIN_DAYS_DEFAULT,
      columns: 'compact',
      showFloor: true,
      empty: 'No strategy has enough forward days to rank yet. Strategies warm up first; see All strategies.',
    };

    const pulse = labPulseItems(f.lab);
    this.querySelector('.fo-lab')!.innerHTML = pulse.length
      ? tilesHtml(pulse, 'fo-lab')
      : '<p class="none">The lab is off on this server, so no new strategies are being discovered.</p>';

    const rows = gateRows(f.tuning);
    this.querySelector('.fo-gate')!.innerHTML = rows.length
      ? '<thead><tr><th scope="col">Setting</th><th scope="col" class="r">Value</th><th scope="col">Bounds</th><th scope="col">Set by</th><th scope="col">Why</th></tr></thead><tbody>' +
        rows
          .map(
            (g) =>
              `<tr data-name="${e(g.name)}"><td>${e(g.label)}</td><td class="r num">${e(g.value)}</td><td class="num">${e(g.bounds)}</td>` +
              `<td>${e(g.setBy)}${g.when !== '—' ? `<br><span class="muted">${e(g.when)}</span>` : ''}</td><td class="reason">${e(g.reason)}</td></tr>`
          )
          .join('') +
        '</tbody>'
      : '<tbody><tr><td class="none">No gate settings reported.</td></tr></tbody>';
  }

  private renderFloors(floors: FloorSummary[]) {
    const box = this.querySelector('.fo-floors')!;
    box.innerHTML = floors
      .map((fl) => {
        const href = `/floors/${encodeURIComponent(fl.id)}`;
        const r = fl.forward.return_pct;
        const stat = (label: string, value: string, cls = '') => `<div><dt>${e(label)}</dt><dd class="${cls}">${value}</dd></div>`;
        return `<div class="panel floor" data-floor="${e(fl.id)}" role="group" aria-labelledby="fo-floor-${e(fl.id)}">
          <div class="floor-head"><span class="rank">${fl.rank === null ? 'unranked' : `#${fl.rank}`}</span>
            <h4 id="fo-floor-${e(fl.id)}"><a href="${href}">${e(fl.name)}</a></h4></div>
          <p class="desc">${e(fl.description)}</p>
          <dl class="stats">
            ${stat('Equity now', e(money(fl.equity_now)))}
            ${stat('Forward return', e(pctPoints(r)), tone(r))}
            ${stat('Sharpe', e(sharpe(fl.forward.sharpe)))}
            ${stat('Max drawdown', e(ddText(fl.forward.max_drawdown)))}
            ${stat('Strategies', `${fl.active_strategies} active / ${fl.strategies}`)}
            ${stat('Traders', String(fl.traders))}
          </dl>
          <p class="best">Best strategy: ${
            fl.best_strategy
              ? `<a href="/strategies/${encodeURIComponent(fl.best_strategy.id)}">${e(fl.best_strategy.name)}</a>`
              : '<span class="muted">none ranked yet</span>'
          }</p>
          ${fl.spark.length >= 2 ? '<trial-sparkline></trial-sparkline>' : ''}
        </div>`;
      })
      .join('');
    for (const fl of floors) {
      const spark = box.querySelector<TrialSparkline>(`[data-floor="${fl.id}"] trial-sparkline`);
      if (spark) spark.data = { equity: fl.spark, benchmark: [], label: `${fl.name}: forward equity` };
    }
  }
}

customElements.define('fund-overview', FundOverview);
