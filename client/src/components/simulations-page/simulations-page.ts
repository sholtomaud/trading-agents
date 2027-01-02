import type { Simulations, Studies } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Router } from '../../core/router/router.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e, formatEventTime, money } from '../../services/format.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { unavailablePart } from '../../services/page-context.ts';
import { simulationsPart } from '../../services/sim-context.ts';
import { costsText } from '../../services/sim-view.ts';
import { batchesAndStudies } from '../../services/study-view.ts';
import { loadMessage } from '../../services/pool-view.ts';
import { messageHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import sims from '../../styles/sims.css?raw';
import template from './simulations-page.html?raw';
import style from './simulations-page.css?raw';

const POLL_MS = 3000;

/** Train the agents and simulate thousands of funds (/api/studies), or a few that train inside (/api/sims); and every one so far. */
export class SimulationsPage extends BaseComponent {
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private filled = false;

  constructor() {
    super(template, pool + sims + style);
  }

  init() {
    this.addEventListener('submit', (ev) => {
      ev.preventDefault();
      const form = ev.target as HTMLFormElement;
      void (form.classList.contains('many') ? this.startMany(form) : this.start(form));
    });
  }

  connected() {
    document.title = 'Simulations · Trading Agents';
    void this.load();
    this.timer = setInterval(() => void this.load(), POLL_MS);
  }

  disconnectedCallback() {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
  }

  private async load() {
    const [r, many] = await Promise.all([this.api.simulations(), this.api.studies()]);
    if (!this.isConnected) return;
    if (r.state !== 'ok' || !r.data.enabled) {
      const m = r.state === 'ok'
        ? { title: 'Simulations are off', text: 'Set enabled = true under [sims] in the server’s settings file, then restart the app.' }
        : loadMessage(r.state, 'Simulations');
      this.querySelector('.notice')!.innerHTML = messageHtml(m);
      this.querySelector<HTMLElement>('.content')!.hidden = true;
      publishContext(this, 'simulations', unavailablePart(m));
      return;
    }
    this.querySelector('.notice')!.innerHTML = '';
    this.querySelector<HTMLElement>('.content')!.hidden = false;
    this.render(r.data, many.state === 'ok' ? many.data : { enabled: false, busy: false, funds: 0, max_funds: 0, costs: null, start_capital: 0, trained_at: null, studies: [] });
  }

  private render(s: Simulations, many: Studies) {
    const form = this.querySelector<HTMLFormElement>('.each')!;
    if (!this.filled) {
      for (const [k, v] of Object.entries(s.defaults)) (form.elements.namedItem(k) as HTMLInputElement | null)!.value = String(v);
      this.filled = true;
    }
    const costs = costsText(s);
    this.querySelector('.costs')!.innerHTML = `${e(costs.text)} <a href="/ceo/settings?form=costs">${costs.missing ? 'Enter your costs first' : 'Change your costs'}</a>`;
    for (const [which, text] of [['.each', 'Run simulations'], ['.many', 'Train and simulate']] as const) {
      const button = this.querySelector<HTMLButtonElement>(`${which} button`)!;
      button.disabled = s.busy;
      button.textContent = s.busy ? 'Simulations are running' : text;
    }
    this.querySelector<HTMLElement>('.new')!.hidden = !many.trained_at;
    this.querySelector('.new span')!.textContent = many.trained_at ? `Train new agents. Otherwise the ones trained ${formatEventTime(many.trained_at)} are used again.` : '';
    const rows = batchesAndStudies(many.studies, s.batches);
    this.querySelector('.batches')!.innerHTML = rows.length
      ? `<table aria-label="Earlier simulations"><thead><tr><th>Simulation</th><th>Started</th><th>How it went</th><th class="r">Funds still open</th><th class="r">Typical ending</th><th class="r">Money you would add</th></tr></thead><tbody>${rows
          .map((b) => `<tr><td><a class="name" href="${b.href}">${e(b.name)}</a><br><span class="muted">${e(b.sub)}</span></td>
            <td class="num">${e(formatEventTime(b.created))}</td><td>${e(b.status)}${b.progress === null ? '' : `<div class="track" aria-hidden="true"><span style="width:${100 * b.progress}%"></span></div>`}</td>
            <td class="r num">${e(b.open)}</td><td class="r num">${e(money(b.typical))}</td><td class="r num">${e(money(b.topUp))}</td></tr>`)
          .join('')}</tbody></table>`
      : '<p class="none">None yet.</p>';
    publishContext(this, 'simulations', simulationsPart(s));
  }

  private async startMany(form: HTMLFormElement) {
    const say = form.querySelector('.message')!;
    const f = new FormData(form);
    form.querySelector('button')!.disabled = true;
    say.textContent = 'Starting…';
    const r = await this.api.startStudy({ funds: Number(f.get('funds')), everyone: f.has('everyone'), retrain: f.has('retrain') });
    if (r.state === 'ok') {
      void Router.getInstance().navigate(`/simulations/many/${r.data.id}`);
      return;
    }
    form.querySelector('button')!.disabled = false;
    say.textContent = r.state === 'invalid' ? r.message : 'Could not reach the server. Nothing was started.';
    say.classList.add('error');
  }

  private async start(form: HTMLFormElement) {
    const say = (text: string, error = false) => {
      const el = form.querySelector('.message')!;
      el.textContent = text;
      el.classList.toggle('error', error);
    };
    const wrong = [...form.querySelectorAll<HTMLInputElement>('input')].find((el) => !el.checkValidity());
    if (wrong) {
      say(`${form.querySelector(`label[for="${wrong.id}"]`)!.textContent}: enter ${wrong.min} to ${wrong.max}.`, true);
      wrong.focus();
      return;
    }
    const f = Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, Number(v)]));
    const button = form.querySelector('button')!;
    button.disabled = true;
    say('Starting…');
    const r = await this.api.startSimulations({ runs: f.runs, days: f.days, randomness: f.randomness, agents_per_room: f.agents_per_room });
    if (r.state === 'ok') {
      void Router.getInstance().navigate(`/simulations/${r.data.id}`);
      return;
    }
    button.disabled = false;
    say(r.state === 'invalid' ? r.message : 'Could not reach the server. Nothing was started.', true);
  }
}

customElements.define('simulations-page', SimulationsPage);
