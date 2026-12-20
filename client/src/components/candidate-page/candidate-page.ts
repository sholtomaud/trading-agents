import type { LabCandidateDetail } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e, pct } from '../../services/format.ts';
import { floorLabel, loadMessage } from '../../services/pool-view.ts';
import { candidateRow } from '../../services/candidates-view.ts';
import { sharpe } from '../../services/trainees-view.ts';
import { STRATEGY_VIEWS, messageHtml, subTabsHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import template from './candidate-page.html?raw';
import style from './candidate-page.css?raw';

const fact = (dt: string, dd: string) => `<dt>${e(dt)}</dt><dd>${dd}</dd>`;
const value = (v: unknown) => (typeof v === 'string' ? v : JSON.stringify(v));
/** A parameter's value; a long list (a genome) folds behind its length. */
const valueHtml = (v: unknown) =>
  Array.isArray(v) && v.length > 8
    ? `<details><summary>${v.length} values</summary><code class="long">${e(value(v))}</code></details>`
    : `<code>${e(value(v))}</code>`;

/**
 * One lab candidate (GET /api/lab/candidates/{id}): its full configuration, the windows and gate
 * rules it was scored under, every evaluation (backtest) and its gate verdict, with links to the
 * trainee that found it and, if it graduated, the strategy it became.
 */
export class CandidatePage extends BaseComponent {
  /** Set by the router. */
  params: Record<string, string> = {};
  private readonly api = new Api(document.baseURI);

  constructor() {
    super(template, pool + style);
  }

  init() {
    this.querySelector('.cd-tabs')!.innerHTML = subTabsHtml('Strategy views', STRATEGY_VIEWS, '/strategies/candidates');
  }

  connected() {
    void this.load();
  }

  private async load() {
    const id = this.params.id ?? '';
    const r = await this.api.labCandidate(id);
    const content = this.querySelector<HTMLElement>('.content')!;
    if (r.state !== 'ok') {
      if (r.state === 'missing') {
        this.querySelector('h1')!.textContent = 'Candidate not found';
        this.querySelector('.notice')!.innerHTML = messageHtml({
          title: `No candidate ${id}`,
          text: 'The trial ledger has no candidate with this id.',
        });
      } else {
        this.querySelector('.notice')!.innerHTML = messageHtml(loadMessage(r.state, 'strategy'));
      }
      content.hidden = true;
      return;
    }
    this.querySelector('.notice')!.innerHTML = '';
    content.hidden = false;
    this.render(r.data);
  }

  private render(d: LabCandidateDetail) {
    const c = candidateRow(d);
    document.title = `${c.name} · Trading Agents`;
    this.querySelector('h1')!.textContent = c.name;
    this.querySelector('[data-testid="subtitle"]')!.innerHTML =
      `Found by <a href="${e(c.agentHref)}">${e(d.agent_id)}</a> in ${e(d.room?.name ?? d.room_id)}` +
      (d.room ? ` (feeds the <a href="/floors/${encodeURIComponent(d.room.floor)}">${e(floorLabel(d.room.floor))}</a> floor)` : '') +
      ` · ${e(c.stage)}`;
    this.querySelector('.cd-banner')!.innerHTML = c.strategyHref
      ? `<strong>Graduated.</strong> It passed the gate and is now a strategy, ranked on forward paper: <a href="${e(c.strategyHref)}">open the strategy</a>.`
      : `<strong>Not a strategy.</strong> These are backtest scores from the lab's search. A candidate becomes a strategy only by passing the gate, and only forward paper results rank it.`;

    const params = Object.entries(d.params);
    this.querySelector('.cd-def')!.innerHTML =
      fact('Family', e(d.family)) +
      fact('Parameters', params.length
        ? `<table class="params-table" aria-label="Parameters"><tbody>${params
            .map(([k, v]) => `<tr><th scope="row"><code>${e(k)}</code></th><td>${valueHtml(v)}</td></tr>`)
            .join('')}</tbody></table>`
        : '—') +
      fact('Symbols', e(d.symbols.join(', ') || '—')) +
      fact('Code hash', `<code data-testid="code-hash">${e(d.code_hash)}</code>`) +
      fact('Trainee', `<a href="${e(c.agentHref)}">${e(d.agent_id)}</a>`);

    const w = d.windows;
    const g = d.gate_rules;
    this.querySelector('.cd-set')!.innerHTML =
      fact('Train window', e(`${w.train.start} to ${w.train.end}`)) +
      fact('Validation window', e(`${w.validation.start} to ${w.validation.end}`)) +
      fact('Test window', e(`${w.test.start} to ${w.test.end}`)) +
      fact('Validation gate', e(`Sharpe ≥ ${g.min_validation_sharpe.toFixed(2)} and ≥ ${g.min_validation_trades} trades to reach the test window`)) +
      fact('Graduation gate', e(`test Sharpe ≥ ${g.min_sharpe.toFixed(2)}, ≥ ${g.min_trades} trades, beats buy-and-hold`)) +
      fact('Trials', e(`${d.room_trials.toLocaleString('en-US')} run in its room (the deflated Sharpe allows for them)`));

    this.querySelector('.cd-ev')!.innerHTML =
      `<thead><tr><th scope="col">Window</th><th scope="col">Dates</th><th scope="col" class="r">Sharpe</th>` +
      `<th scope="col" class="r">Return</th><th scope="col" class="r">Max DD</th><th scope="col" class="r">Trades</th>` +
      `<th scope="col" class="r">Buy-and-hold</th></tr></thead><tbody>` +
      d.history
        .map(
          (h) => `<tr><td>${e(h.window)}</td><td>${e(`${h.start} to ${h.end}`)}</td>
            <td class="r">${e(sharpe(h.metrics.sharpe))}</td><td class="r">${e(pct(h.metrics.total_return))}</td>
            <td class="r">${e(pct(h.metrics.max_dd, { signed: false }))}</td>
            <td class="r">${e(h.metrics.trades === null || h.metrics.trades === undefined ? '—' : String(h.metrics.trades))}</td>
            <td class="r">${e(pct(h.metrics.buy_and_hold_return))}</td></tr>`
        )
        .join('') +
      '</tbody>';

    const v = d.gate;
    this.querySelector('.cd-gate')!.innerHTML = v
      ? `<p class="lead">${v.passed ? 'Passed' : 'Failed'} on ${e(v.created_at.slice(0, 10))}, after ${v.n_trials.toLocaleString('en-US')} trials in its room` +
        (v.deflated_sharpe === null ? '.' : ` (deflated Sharpe ${v.deflated_sharpe.toFixed(2)}).`) +
        `</p><ul class="reasons">${v.reasons
          .map((x) => `<li class="${x.passed ? 'up' : 'down'}">${x.passed ? '✓' : '✗'} ${e(x.text)}</li>`)
          .join('')}</ul>`
      : `<p class="none">Not scored on the test window: ${
          d.validation_sharpe === null
            ? 'it never reached validation (its trainee picked another configuration).'
            : 'its validation score did not reach the validation gate.'
        }</p>`;
  }
}

customElements.define('candidate-page', CandidatePage);
