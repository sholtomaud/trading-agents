import type { LabAgentDetail, LabCandidate, LabRooms } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e, money, pct } from '../../services/format.ts';
import {
  ago,
  behaviourBars,
  familyLabel,
  gateView,
  sharpe,
  STATE_LABELS,
  trainingCurve,
  windowText,
} from '../../services/trainees-view.ts';
import template from './trainee-page.html?raw';
import style from './trainee-page.css?raw';

const POLL_MS = 5000;
const FLOORS = { directional: 'Directional floor', market_neutral: 'Market-neutral floor' } as const;
const tone = (v: number | null | undefined) =>
  v === null || v === undefined ? '' : v >= 0.005 ? 'up' : v <= -0.005 ? 'down' : '';

/**
 * One trainee agent: its training curve, its best candidates, the test-window verdict of the gate
 * and, for a graduate, its frozen definition. Polls GET /api/lab/agents/{id}.
 */
export class TraineePage extends BaseComponent {
  /** Set by the router. */
  params: Record<string, string> = {};
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private lab: LabRooms | null = null;
  private last = '';
  private width = 0;
  private observer: ResizeObserver | null = null;
  private agent: LabAgentDetail | null = null;

  constructor() {
    super(template, style);
  }

  connected() {
    this.last = '';
    void this.load();
    this.timer = setInterval(() => void this.load(), POLL_MS);
    this.observer = new ResizeObserver(() => {
      const w = Math.round(this.querySelector<HTMLElement>('.curve')!.clientWidth);
      if (w && w !== this.width && this.agent) this.renderCurve(this.agent);
    });
    this.observer.observe(this.querySelector('.curve')!);
  }

  disconnectedCallback() {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
    this.observer?.disconnect();
    this.observer = null;
  }

  private async load() {
    const id = this.params.id ?? '';
    document.title = `${id} · Trainees · Trading Agents`;
    let a: LabAgentDetail | null;
    try {
      this.lab ??= await this.api.labRooms();
      a = await this.api.labAgent(id);
    } catch {
      this.notice(id, 'Could not reach the agent server. Retrying…');
      return;
    }
    if (!a) {
      this.notice(
        'Trainee not found',
        this.lab && !this.lab.enabled ? 'The lab is off on this server.' : `There is no trainee called “${e(id)}”.`
      );
      return;
    }
    const key = JSON.stringify(a);
    if (key === this.last) return;
    this.last = key;
    this.agent = a;
    this.render(a);
  }

  private notice(title: string, html: string) {
    this.querySelector('h1')!.textContent = title;
    this.querySelector('[data-testid="subtitle"]')!.textContent = '';
    this.querySelector('.notice')!.innerHTML = `<div class="empty"><p>${html}</p></div>`;
    this.querySelector<HTMLElement>('.content')!.hidden = true;
  }

  private render(a: LabAgentDetail) {
    this.querySelector('h1')!.innerHTML =
      `${e(a.id)} <span class="badge state-${a.state}" data-testid="state">${e(STATE_LABELS[a.state])}</span>`;
    this.querySelector('[data-testid="subtitle"]')!.textContent =
      `${familyLabel(a.family)} · ${a.room?.name ?? a.room_id} · ${a.room ? FLOORS[a.room.floor] : ''} · ${
        a.room?.universe.join(', ') ?? ''
      }`;
    this.querySelector('.notice')!.innerHTML = a.note
      ? `<p class="banner" data-testid="note">${e(a.note)}</p>`
      : a.retired_reason
        ? `<p class="banner" data-testid="note">Retired: ${e(a.retired_reason)}.</p>`
        : '';
    this.querySelector<HTMLElement>('.content')!.hidden = false;

    const kpis: [string, string, string, string][] = [
      ['Generation', String(a.generation), a.stagnant ? `${a.stagnant} without a better validation score` : 'improving', ''],
      ['Trials', a.trials.toLocaleString('en-US'), `of ${a.room_trials.toLocaleString('en-US')} in the room`, ''],
      ['Best train Sharpe', sharpe(a.best_train), 'backtest, train window', tone(a.best_train)],
      ['Best validation Sharpe', sharpe(a.best_validation), 'backtest, validation window', tone(a.best_validation)],
      ['Test window', a.test ? (a.test.passed ? 'Passed' : 'Failed') : 'Not tested', a.tests ? `${a.tests} candidate${a.tests > 1 ? 's' : ''} scored` : 'scored once per candidate', a.test ? (a.test.passed ? 'up' : 'down') : ''],
      ['Last activity', ago(a.last_activity, Date.now()), `seed ${a.seed} · ${a.strikes} strikes`, ''],
    ];
    this.querySelector('.kpis')!.innerHTML = kpis
      .map(
        ([label, value, sub, t], i) => `<div class="kpi" role="listitem" aria-labelledby="kpi-${i}">
          <span class="label" id="kpi-${i}">${e(label)}</span><span class="value ${t}">${e(value)}</span><span class="sub">${e(sub)}</span>
        </div>`
      )
      .join('');
    this.renderCurve(a);
    this.renderGate(a);
    this.renderTrading(a);
    this.querySelector('.candidates')!.innerHTML = a.candidates.length
      ? candidateTable('Best candidates', a.candidates, true)
      : `<p class="none">No candidate has a validation score yet.</p>`;
    this.querySelector('.behaviour')!.innerHTML = a.behaviour
      ? `<ul class="bars" aria-label="Behaviour descriptors">${behaviourBars(a.behaviour)
          .map(
            (b) => `<li><span class="b-label">${e(b.label)}</span>
              <span class="track" role="meter" aria-label="${e(b.label)}" aria-valuemin="0" aria-valuemax="1" aria-valuenow="${b.value.toFixed(3)}">
                <span class="fill" style="width:${b.percent}%"></span></span>
              <span class="b-value num">${b.value.toFixed(2)}</span><span class="b-hint">${e(b.hint)}</span></li>`
          )
          .join('')}</ul><p class="caption">The room's diversity archive bins these four axes; a candidate in an empty cell earns a novelty bonus on the train window only.</p>`
      : `<p class="none">No candidate has a validation score yet.</p>`;
    this.querySelector('.recent')!.innerHTML = a.recent.length
      ? candidateTable('Recent trials', a.recent, false)
      : `<p class="none">No trials yet.</p>`;
  }

  private renderCurve(a: LabAgentDetail) {
    const box = this.querySelector<HTMLElement>('.curve')!;
    const width = (this.width = Math.round(box.clientWidth) || 640);
    const m = trainingCurve(a.curve, width, 240);
    if (!m) {
      box.innerHTML = `<p class="none">The curve starts after its second generation.</p>`;
      return;
    }
    const { plot } = m;
    const label = `Training curve, generations ${a.curve[0].generation} to ${a.curve.at(-1)!.generation}`;
    box.innerHTML = `<svg role="img" aria-label="${e(label)}" viewBox="0 0 ${m.width} ${m.height}" height="${m.height}">
      <g class="grid">${m.yTicks
        .map(
          (t) => `<line class="${t.value === 0 ? 'zero' : ''}" x1="${plot.left}" x2="${plot.right}" y1="${t.y}" y2="${t.y}"/>
            <text x="${plot.left - 8}" y="${t.y}" text-anchor="end" dominant-baseline="middle">${e(t.label)}</text>`
        )
        .join('')}</g>
      <g>${m.xTicks.map((t) => `<text x="${t.x}" y="${plot.bottom + 18}" text-anchor="middle">${e(t.label)}</text>`).join('')}</g>
      ${m.lines.map((l) => `<path class="line ${l.key}" d="${l.d}"/>`).join('')}
      ${m.dots.map((d) => `<circle class="dot" cx="${d.x}" cy="${d.y}" r="2.5"/>`).join('')}
    </svg>`;
  }

  private renderGate(a: LabAgentDetail) {
    const box = this.querySelector('.gate')!;
    const g = this.lab?.gate;
    if (!a.gate.length) {
      box.innerHTML = `<p class="none">Not on the test window yet. A candidate goes there once its validation Sharpe reaches ${
        g ? g.min_validation_sharpe.toFixed(2) : '—'
      } with at least ${g?.min_validation_trades ?? '—'} trades, and is scored there once.</p>`;
      return;
    }
    const v = gateView(a.gate.at(-1)!);
    const m = v.metrics;
    box.innerHTML = `<p class="verdict ${v.tone}" data-testid="verdict">${e(v.title)}</p>
      <p class="caption">${e(v.window)} · trial #${a.gate.at(-1)!.trial_id}</p>
      <ul class="reasons" aria-label="Gate rules">${v.reasons
        .map((r) => `<li class="${r.passed ? 'up' : 'down'}"><span aria-hidden="true">${r.mark}</span> ${e(r.text)}</li>`)
        .join('')}</ul>
      ${
        m
          ? `<dl class="pairs num">
        <div><dt>Return</dt><dd class="${tone(m.total_return)}">${e(pct(m.total_return))}</dd></div>
        <div><dt>Buy-and-hold</dt><dd>${e(pct(m.buy_and_hold_return))}</dd></div>
        <div><dt>Max drawdown</dt><dd>${e(pct(m.max_dd, { signed: false }))}</dd></div>
        <div><dt>Fees</dt><dd>${e(money(m.fees))}</dd></div>
      </dl>`
          : ''
      }
      <p class="caption" data-testid="deflated">${e(v.deflated)}</p>
      ${a.gate.length > 1 ? `<p class="caption">${a.gate.length - 1} earlier candidate${a.gate.length > 2 ? 's' : ''} of this agent also went to the test window and failed.</p>` : ''}`;
  }

  private renderTrading(a: LabAgentDetail) {
    const box = this.querySelector('.trading')!;
    const gr = a.graduate;
    if (!gr) {
      box.innerHTML = `<p class="none" data-testid="trading-none">No trading. Only a graduate trades, as a forward paper trial on a floor, and this agent has not passed the gate.</p>`;
      return;
    }
    box.innerHTML = `<p class="banner" data-testid="forward-note">Frozen ${e(gr.created_at.slice(0, 10))}. It joins the ${e(
      FLOORS[gr.floor]
    )} as a forward paper trial in the next package (floor manager v2). It has no positions and no forward results yet.</p>
      <dl class="pairs">
        <div><dt>Family</dt><dd>${e(familyLabel(gr.family))}</dd></div>
        <div><dt>Symbols</dt><dd>${e(gr.symbols.join(', ') || '—')}</dd></div>
        <div><dt>Configuration</dt><dd>${e(gr.params_summary)}</dd></div>
        <div><dt>Data cut-off</dt><dd>${e(gr.data_cutoff)}</dd></div>
        <div><dt>Code hash</dt><dd class="mono" data-testid="code-hash">${e(gr.code_hash.slice(0, 12))}</dd></div>
        <div><dt>Deflated Sharpe</dt><dd>${gr.deflated_sharpe === null ? '—' : gr.deflated_sharpe.toFixed(2)} (N = ${gr.n_trials.toLocaleString('en-US')})</dd></div>
        <div><dt>Windows</dt><dd>train ${e(windowText(gr.windows.train))}, validation ${e(windowText(gr.windows.validation))}, test ${e(windowText(gr.windows.test))}</dd></div>
      </dl>`;
  }
}

function candidateTable(label: string, rows: LabCandidate[], withTrain: boolean): string {
  const body = rows
    .map(
      (c) => `<tr aria-label="Trial ${c.trial_id}">
        <td data-label="Trial" class="num">#${c.trial_id}<span class="sub">${e(c.window)}</span></td>
        <td data-label="Configuration" class="wide">${e(c.params)}</td>
        ${withTrain ? `<td data-label="Train Sharpe" class="r num ${tone(c.train?.sharpe)}">${e(sharpe(c.train?.sharpe))}</td>` : ''}
        <td data-label="${withTrain ? 'Validation Sharpe' : 'Sharpe'}" class="r num ${tone(c.metrics.sharpe)}">${e(sharpe(c.metrics.sharpe))}</td>
        <td data-label="Return" class="r num ${tone(c.metrics.total_return)}">${e(pct(c.metrics.total_return))}</td>
        <td data-label="Buy-and-hold" class="r num">${e(pct(c.metrics.buy_and_hold_return))}</td>
        <td data-label="Trades" class="r num">${c.metrics.trades ?? '—'}</td>
        <td data-label="Max drawdown" class="r num">${e(pct(c.metrics.max_dd, { signed: false }))}</td>
        ${withTrain ? `<td data-label="Test window">${c.tested ? 'scored' : '—'}</td>` : ''}
      </tr>`
    )
    .join('');
  return `<table aria-label="${e(label)}"><thead><tr><th>Trial</th><th>Configuration</th>${
    withTrain ? '<th class="r">Train Sharpe</th><th class="r">Validation Sharpe</th>' : '<th class="r">Sharpe</th>'
  }<th class="r">Return</th><th class="r">Buy-and-hold</th><th class="r">Trades</th><th class="r">Max DD</th>${
    withTrain ? '<th>Test window</th>' : ''
  }</tr></thead><tbody>${body}</tbody></table>`;
}

customElements.define('trainee-page', TraineePage);
