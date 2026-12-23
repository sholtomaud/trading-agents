import type { SimBatchDetail } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Router } from '../../core/router/router.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { unavailablePart } from '../../services/page-context.ts';
import { batchPart } from '../../services/sim-context.ts';
import { batchStatus, isActive, outcomeTiles, pickOf, picks, planText, runRow, safetyText, sortedRuns } from '../../services/sim-view.ts';
import { loadMessage } from '../../services/pool-view.ts';
import { messageHtml, tilesHtml } from '../pool-markup.ts';
import '../sim-chart/sim-chart.ts';
import type { SimChart } from '../sim-chart/sim-chart.ts';
import pool from '../../styles/pool.css?raw';
import sims from '../../styles/sims.css?raw';
import template from './sim-batch-page.html?raw';
import style from './sim-batch-page.css?raw';

const POLL_MS = 2000;

/** One batch: how the runs are going, then how many funds lasted, the spread of endings, and every run to replay. */
export class SimBatchPage extends BaseComponent {
  /** Set by the router. */
  batch = '';
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setTimeout> | null = null;
  private sure = false;

  constructor() {
    super(template, pool + sims + style);
  }

  init() {
    this.delegate('click', '[data-act="stop"]', () => void this.stop());
    this.delegate('click', '[data-act="delete"]', (_ev, el) => {
      if (this.sure) return void this.erase();
      this.sure = true;
      el.textContent = 'Delete it and its replays?';
    });
  }

  connected() {
    document.title = `Simulation ${this.batch} · Trading Agents`;
    this.querySelector('h1')!.textContent = `Simulation ${this.batch}`;
    void this.load();
  }

  disconnectedCallback() {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
  }

  private async load() {
    const r = await this.api.simulation(this.batch);
    if (!this.isConnected) return;
    if (r.state === 'ok') this.render(r.data);
    else this.unavailable(r.state);
    if (r.state === 'missing' || (r.state === 'ok' && !isActive(r.data))) return;
    this.timer = setTimeout(() => void this.load(), POLL_MS);
  }

  private unavailable(state: 'starting' | 'missing' | 'offline') {
    const m = state === 'missing' ? { title: 'No such simulation', text: 'It may have been deleted.' } : loadMessage(state, 'The simulation');
    this.querySelector('.notice')!.innerHTML = messageHtml(m);
    this.querySelector<HTMLElement>('.content')!.hidden = true;
    publishContext(this, 'simulation', unavailablePart(m));
  }

  private async stop() {
    const r = await this.api.stopSimulation(this.batch);
    if (r.state === 'ok') this.render(r.data);
    else this.querySelector('.message')!.textContent = 'Could not stop it. Try again.';
  }

  private async erase() {
    const r = await this.api.deleteSimulation(this.batch);
    if (r.state === 'ok') void Router.getInstance().navigate('/simulations');
    else this.querySelector('.message')!.textContent = 'Could not delete it. Try again.';
  }

  private render(b: SimBatchDetail) {
    const $ = <T extends HTMLElement>(s: string) => this.querySelector<T>(s)!;
    $('.notice').innerHTML = '';
    $('.content').hidden = false;
    $('.plan').textContent = planText(b.plan);
    $('[data-testid="status"]').textContent = batchStatus(b);
    const active = isActive(b);
    const lived = b.runs.reduce((t, r) => t + (r.state === 'done' ? b.plan.days : r.day), 0);
    $('.progress .track').hidden = !active;
    $('.progress .track span').style.width = `${(100 * lived) / (b.plan.days * b.plan.runs)}%`;
    $('[data-act="stop"]').hidden = !active;

    const o = b.outcome;
    for (const s of ['.outcome', '.watch', '.curves']) $(s).hidden = !o;
    if (o) {
      $('[data-testid="safety"]').textContent = (active ? 'So far: ' : '') + safetyText(o, b.plan.days);
      $('.tiles').innerHTML = tilesHtml(outcomeTiles(o, b.plan.days), 'sim');
      $('.picks').innerHTML = picks(o)
        .map((p) => `<a href="/simulations/${b.id}/${p.n}">${e(p.label)} run <span class="muted">(run ${p.n})</span></a>`)
        .join('');
      const done = b.runs.filter((r) => r.summary);
      const pickedLast = done.slice().sort((x, y) => Number(!!pickOf(o, x.n)) - Number(!!pickOf(o, y.n)));
      this.querySelector<SimChart>('sim-chart')!.data = {
        label: `Money left by day in ${done.length} simulated funds`,
        days: b.plan.days,
        legend: false,
        height: 280,
        lines: pickedLast.map((r) => {
          const pick = pickOf(o, r.n);
          return { key: String(r.n), label: `Run ${r.n}`, points: r.curve, role: pick ? 'main' : 'each', end: pick.split(',')[0] || undefined };
        }),
      };
    }

    $('.runs').innerHTML = `<table aria-label="Every run"><thead><tr><th>Run</th><th>How it went</th><th class="r">Ended with</th><th class="r">Made by trading</th><th class="r">Costs</th><th class="r">Holding bitcoin</th><th>Training</th></tr></thead><tbody>${sortedRuns(b)
      .map((r) => runRow(b, r))
      .map((r) => `<tr aria-label="Run ${r.n}"><td>${r.href ? `<a class="name" href="${r.href}">Run ${r.n}</a>` : `Run ${r.n}`}${r.pick ? ` <span class="tag">${e(r.pick)}</span>` : ''}</td>
        <td>${r.state === 'running' ? `${e(r.stateText)}<div class="track" aria-hidden="true"><span style="width:${100 * r.progress}%"></span></div>` : e(r.how || r.stateText)}</td>
        <td class="r num ${r.endedTone}">${e(r.ended)}</td><td class="r num ${r.tradingTone}">${e(r.trading)}</td><td class="r num">${e(r.costs)}</td><td class="r num">${e(r.bitcoin)}</td><td class="num">${e(r.training)}</td></tr>`)
      .join('')}</tbody></table>`;

    const h = b.history;
    $('[data-testid="note"]').innerHTML = `<strong>Simulated money on made-up markets, not a result of the fund.</strong> ${
      h ? `Markets are drawn from recorded prices of ${e(h.coins.join(', '))}, ${e(h.first)} to ${e(h.last)}${h.recorded_for_tests ? ' (the small recording used for tests)' : ''}. In each run the agents train on some of those days and trade on others they never saw.` : ''
    }${o ? ` Agents tried ${o.trials.toLocaleString('en-US')} strategies in all, so the best run is partly luck.` : ''}`;
    publishContext(this, 'simulation', batchPart(b));
  }
}

customElements.define('sim-batch-page', SimBatchPage);
