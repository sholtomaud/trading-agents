import type { Trial } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { escapeHtml as e, money, pct, trend } from '../../services/format.ts';
import { dayProgress } from '../../services/home-view.ts';
import {
  benchmarkReturnPct,
  engineLabel,
  excessReturn,
  hasResults,
  lastEquity,
  maxDrawdown,
  pnl,
  positionLabel,
  returnPct,
} from '../../services/trial-metrics.ts';
import '../trial-sparkline/trial-sparkline.ts';
import type { TrialSparkline } from '../trial-sparkline/trial-sparkline.ts';
import template from './trial-card.html?raw';
import style from './trial-card.css?raw';

const HOURGLASS = `<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 2h12M6 22h12M7 2v4l5 6-5 6v4M17 2v4l-5 6 5 6v4"/></svg>`;
const WARNING = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3 2 21h20L12 3zM12 10v5M12 18h.01"/></svg>`;

const signedClass = (v: number | null) => (v === null ? '' : trend(v, 0.00005));

/** One paper trial: equity, P&L, sparkline against BTC, drawdown, days elapsed, caveat. */
export class TrialCard extends BaseComponent {
  #trial: Trial | null = null;

  constructor() {
    super(template, style);
  }

  get trial(): Trial | null {
    return this.#trial;
  }

  set trial(trial: Trial) {
    if (trial === this.#trial) return;
    this.#trial = trial;
    if (this.isConnected) this.render();
  }

  connected() {
    this.render();
  }

  private render() {
    const t = this.#trial;
    const article = this.querySelector('article');
    if (!t || !article) return;
    const titleId = `trial-${t.id}`;
    article.setAttribute('aria-labelledby', titleId);
    const progress = dayProgress(t);
    const badges = [`<span class="badge">${e(engineLabel(t.engine))}</span>`];
    if (t.estimated) badges.push('<span class="badge warn" data-testid="estimated">estimated funding</span>');
    if (t.status === 'halted') badges.push('<span class="badge down">halted</span>');
    if (t.status === 'finished') badges.push('<span class="badge">finished</span>');

    article.innerHTML = `
      <div class="head">
        <h2 id="${titleId}"><a href="/trials/${encodeURIComponent(t.id)}">${e(t.name)}</a></h2>
        <div class="badges">${badges.join('')}</div>
      </div>
      ${hasResults(t) ? this.results(t) : this.waiting(t)}
      <div class="progress">
        <div class="row"><span>${progress.label}</span><span class="since">since ${e(t.trial_start)}</span></div>
        <div class="track" role="progressbar" aria-label="Days elapsed" aria-valuemin="0" aria-valuemax="${t.planned_days}" aria-valuenow="${Math.round(progress.fraction * t.planned_days)}">
          <div class="fill" style="width:${(progress.fraction * 100).toFixed(2)}%"></div>
        </div>
      </div>
      ${t.caveat ? `<p class="caveat" data-testid="caveat" title="${e(t.caveat)}">${WARNING}<span>${e(t.caveat)}</span></p>` : ''}`;

    const spark = article.querySelector<TrialSparkline>('trial-sparkline');
    if (spark) {
      spark.data = {
        equity: t.equity.map(([, v]) => v),
        benchmark: t.benchmark?.equity.map(([, v]) => v) ?? [],
        label: `Equity${t.benchmark ? ` against ${t.benchmark.name}` : ''}`,
      };
    }
  }

  private results(t: Trial): string {
    const p = pnl(t);
    const bench = benchmarkReturnPct(t);
    const excess = excessReturn(t);
    return `
      <div class="value">
        <span class="equity num" data-testid="equity">${money(lastEquity(t))}</span>
        <span class="pnl num ${trend(p)}" data-testid="pnl">${money(p, { signed: true })} ${pct(returnPct(t))}</span>
      </div>
      <trial-sparkline></trial-sparkline>
      <dl class="stats num">
        <div><dt>Max drawdown</dt><dd>${pct(maxDrawdown(t), { signed: false })}</dd></div>
        <div><dt>${e(t.benchmark?.name ?? 'Benchmark')}</dt><dd class="${signedClass(bench)}">${pct(bench)}</dd></div>
        <div><dt>vs BTC</dt><dd class="${signedClass(excess)}">${pct(excess)}</dd></div>
        <div><dt>Position</dt><dd>${e(positionLabel(t))}</dd></div>
      </dl>`;
  }

  private waiting(t: Trial): string {
    return `
      <div class="empty waiting">
        ${HOURGLASS}
        <strong>Waiting for the first full day</strong>
        <span>Started ${e(t.trial_start)}. Results appear once Binance publishes a complete day after the freeze.</span>
      </div>`;
  }
}

customElements.define('trial-card', TrialCard);
