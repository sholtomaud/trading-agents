import type { StudyDetail, StudyPay } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Router } from '../../core/router/router.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e, money, trend } from '../../services/format.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { unavailablePart } from '../../services/page-context.ts';
import { studyPart } from '../../services/sim-context.ts';
import { outcomeTiles, picks, safetyText } from '../../services/sim-view.ts';
import { agentLine, agentsText, statement, studyActive, studyChart, studyNote, studyProgress, studyStatus, studyTitle, type StatementRow } from '../../services/study-view.ts';
import { payAnswer, payRows, payRule, paySteps } from '../../services/study-pay.ts';
import { loadMessage } from '../../services/pool-view.ts';
import { sharpe } from '../../services/trainees-view.ts';
import { messageHtml, tilesHtml } from '../pool-markup.ts';
import '../sim-chart/sim-chart.ts';
import type { SimChart } from '../sim-chart/sim-chart.ts';
import pool from '../../styles/pool.css?raw';
import sims from '../../styles/sims.css?raw';
import template from './study-page.html?raw';
import style from './study-page.css?raw';

const POLL_MS = 2000;
const TILES = ['Funds still open', 'Money you would add', 'Typical ending', 'Worst ending'];

/** One study: agents trained once, then thousands of funds. Is the fund safe, where the money went, and who made it. */
export class StudyPage extends BaseComponent {
  /** Set by the router. */
  study = '';
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setTimeout> | null = null;
  private sure = false;
  private funds = 0;
  /** The study on the page, and its answer about pay once it has one. */
  private shown: StudyDetail | null = null;
  private pay: StudyPay | null = null;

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
    this.addEventListener('submit', (ev) => {
      ev.preventDefault();
      if ((ev.target as HTMLElement).matches('.goal')) return void this.askPay(true);
      const input = this.querySelector<HTMLInputElement>('.picks input')!;
      if (input.value && input.checkValidity()) void Router.getInstance().navigate(`/simulations/many/${this.study}/${input.value}`);
      else this.querySelector('.picks .message')!.textContent = `Enter 1 to ${this.funds.toLocaleString('en-US')}.`;
    });
    this.querySelector('details')!.addEventListener('toggle', () => void this.agents());
  }

  connected() {
    document.title = 'Simulated funds · Trading Agents';
    void this.load();
  }

  disconnectedCallback() {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
  }

  private async load() {
    const r = await this.api.study(this.study);
    if (!this.isConnected) return;
    if (r.state === 'ok') this.render(r.data);
    else this.unavailable(r.state);
    if (r.state === 'missing' || (r.state === 'ok' && !studyActive(r.data))) return;
    this.timer = setTimeout(() => void this.load(), POLL_MS);
  }

  private unavailable(state: 'starting' | 'missing' | 'offline') {
    const m = state === 'missing' ? { title: 'No such simulation', text: 'It may have been deleted.' } : loadMessage(state, 'The simulation');
    this.querySelector('.notice')!.innerHTML = messageHtml(m);
    this.querySelector<HTMLElement>('.content')!.hidden = true;
    publishContext(this, 'simulation', unavailablePart(m));
  }

  private async stop() {
    const r = await this.api.stopStudy(this.study);
    if (r.state === 'ok') this.render(r.data);
    else this.querySelector('.progress .message')!.textContent = 'Could not stop it. Try again.';
  }

  private async erase() {
    const r = await this.api.deleteStudy(this.study);
    if (r.state === 'ok') void Router.getInstance().navigate('/simulations');
    else this.querySelector('.progress .message')!.textContent = 'Could not delete it. Try again.';
  }

  /** Once the study is over: for the goal in the settings, then for any other the owner types. */
  private async askPay(typed = false) {
    const input = this.querySelector<HTMLInputElement>('.goal input')!;
    const message = this.querySelector('.goal .message')!;
    message.textContent = '';
    if (typed && !input.checkValidity()) {
      message.textContent = 'Enter 1,000 to 10,000,000 in whole thousands.';
      return;
    }
    const r = await this.api.studyPay(this.study, typed ? Number(input.value) : undefined);
    if (r.state === 'ok') this.pay = r.data;
    else if (typed) message.textContent = 'Could not work it out. Try again.';
    if (this.isConnected && this.shown) this.render(this.shown);
  }

  private renderPay(s: StudyDetail) {
    const p = this.pay;
    const panel = this.querySelector<HTMLElement>('.pay')!;
    panel.hidden = !p || !p.funds || p.funds !== s.finished;      // a study from before this was kept has no answer
    if (!p || panel.hidden) return;
    panel.querySelector('[data-testid="pay-answer"]')!.textContent = payAnswer(p);
    panel.querySelector('.goal label')!.textContent = `Pay you want a year, after tax (${p.currency})`;
    const input = panel.querySelector<HTMLInputElement>('.goal input')!;
    if (document.activeElement !== input) input.value = String(p.goal);
    panel.querySelector('.pays')!.innerHTML = paysHtml(p);
    panel.querySelector('[data-testid="pay-rule"]')!.textContent = payRule(p);
  }

  /** The list is a few hundred rows, so it is asked for once somebody opens it. */
  private async agents() {
    const box = this.querySelector<HTMLElement>('.agents')!;
    if (!this.querySelector('details')!.open || box.childElementCount) return;
    const r = await this.api.studyAgents(this.study);
    if (r.state !== 'ok') {
      box.textContent = 'Could not load the agents.';
      return;
    }
    box.innerHTML = `<table aria-label="Every agent"><thead><tr><th>Trainee</th><th>Kind</th><th>How it went</th><th class="r">Strategies tried</th><th class="r">Best score</th></tr></thead><tbody>${r.data
      .map(agentLine)
      .map((a) => `<tr class="${a.passed ? 'passed' : ''}"><td class="num">${e(a.id)}</td><td>${e(a.family)}</td><td${a.why ? ` title="${e(a.why)}"` : ''}>${e(a.result)}</td><td class="r num">${a.tried.toLocaleString('en-US')}</td><td class="r num">${a.score === null ? '—' : sharpe(a.score)}</td></tr>`)
      .join('')}</tbody></table>`;
  }

  private render(s: StudyDetail) {
    const $ = <T extends HTMLElement>(q: string) => this.querySelector<T>(q)!;
    this.funds = s.plan.funds;
    const first = !this.shown || studyActive(this.shown);
    this.shown = s;
    if (first && s.outcome && !studyActive(s)) void this.askPay();
    $('.notice').innerHTML = '';
    $('.content').hidden = false;
    $('h1').textContent = studyTitle(s);
    document.title = `${studyTitle(s)} · Trading Agents`;
    $('[data-testid="status"]').textContent = studyStatus(s);
    const active = studyActive(s);
    $('.progress .track').hidden = !active;
    $('.progress .track span').style.width = `${100 * studyProgress(s)}%`;
    $('[data-act="stop"]').hidden = !active;

    const o = s.outcome;
    $('.results').hidden = !o;
    if (o) {
      $('[data-testid="safety"]').textContent = (active ? 'So far: ' : '') + safetyText(o, s.plan.days);
      $('.tiles').innerHTML = tilesHtml(outcomeTiles(o, s.plan.days).filter((t) => TILES.includes(t.label)), 'study');
      $('.statement').innerHTML = statementHtml(statement(s));
      this.querySelector<SimChart>('sim-chart')!.data = studyChart(s);
      const links = picks(o).map((p) => `<a href="/simulations/many/${s.id}/${p.n}">${e(p.label)} fund</a>`).join('');
      if ($('.picks').dataset.shown !== links) {
        $('.picks').dataset.shown = links;
        $('.picks').innerHTML = `${links}<label for="fund-number">or number</label><input id="fund-number" type="number" min="1" max="${s.plan.funds}" required /><button type="submit">Replay</button><span class="message" role="status"></span>`;
      }
    }
    this.renderPay(s);
    $('.training').hidden = !s.training?.trained_at || s.state === 'training';
    $('[data-testid="training"]').textContent = agentsText(s);
    $('[data-testid="note"]').innerHTML = `<strong>Simulated money on made-up markets, not a result of the fund.</strong> ${e(studyNote(s))}`;
    publishContext(this, 'simulation', studyPart(s, this.pay));
  }
}

function paysHtml(p: StudyPay): string {
  const head = paySteps(p).map((x) => `<th class="r" data-glossary="sim_pay" tabindex="0">${e(x)}</th>`).join('');
  return `<table aria-label="Funds that could pay you"><thead><tr><th>Invested</th>${head}</tr></thead><tbody>${payRows(p)
    .map((r) => `<tr class="${r.total ? 'total' : ''}"><td>${e(r.label)}</td>${r.cells.map((c) => `<td class="r num ${c.good ? 'up' : ''}">${e(c.text)}</td>`).join('')}</tr>`)
    .join('')}</tbody></table>`;
}

const amount = (v: number | null, signed = true) => (v === null ? '' : e(money(v, { signed })));

function statementHtml(rows: StatementRow[]): string {
  return `<table aria-label="Profit, loss and spend"><thead><tr><th>Money</th><th class="r">Average fund</th><th class="r">Bad luck</th><th class="r">Good luck</th><th class="r">Made money in</th></tr></thead><tbody>${rows
    .map((r) => {
      const plain = r.kind === 'start' || r.kind === 'total';
      const tone = (v: number | null) => (plain ? '' : trend(v, 0.5));
      return `<tr class="${r.kind}"><td>${e(r.label)}${r.sub ? `<small>${e(r.sub)}</small>` : ''}</td><td class="r num ${tone(r.average)}">${amount(r.average, !plain)}</td><td class="r num ${tone(r.low)}">${amount(r.low)}</td><td class="r num ${tone(r.high)}">${amount(r.high)}</td><td class="r num">${e(r.won)}</td></tr>`;
    })
    .join('')}</tbody></table>`;
}

customElements.define('study-page', StudyPage);
