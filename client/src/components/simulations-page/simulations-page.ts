import type { Simulations } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Router } from '../../core/router/router.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e, formatEventTime, money } from '../../services/format.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { unavailablePart } from '../../services/page-context.ts';
import { simulationsPart } from '../../services/sim-context.ts';
import { batchStatus, costsText, isActive, planText } from '../../services/sim-view.ts';
import { loadMessage } from '../../services/pool-view.ts';
import { messageHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import sims from '../../styles/sims.css?raw';
import template from './simulations-page.html?raw';
import style from './simulations-page.css?raw';

const POLL_MS = 3000;

/** Start a batch of simulated funds, and every batch so far (GET and POST /api/sims). */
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
      void this.start(ev.target as HTMLFormElement);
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
    const r = await this.api.simulations();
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
    this.render(r.data);
  }

  private render(s: Simulations) {
    const form = this.querySelector('form')!;
    if (!this.filled) {
      for (const [k, v] of Object.entries(s.defaults)) (form.elements.namedItem(k) as HTMLInputElement | null)!.value = String(v);
      this.filled = true;
    }
    const costs = costsText(s);
    this.querySelector('.costs')!.innerHTML = `${e(costs.text)} <a href="/ceo/settings?form=costs">${costs.missing ? 'Enter your costs first' : 'Change your costs'}</a>`;
    const button = form.querySelector('button')!;
    button.disabled = s.busy;
    button.textContent = s.busy ? 'Simulations are running' : 'Run simulations';
    this.querySelector('.batches')!.innerHTML = s.batches.length
      ? `<table aria-label="Earlier runs"><thead><tr><th>Batch</th><th>Started</th><th>How it went</th><th class="r">Funds still open</th><th class="r">Typical ending</th><th class="r">Money you would add</th></tr></thead><tbody>${s.batches
          .map((b) => `<tr><td><a class="name" href="/simulations/${b.id}">Simulation ${b.id}</a><br><span class="muted">${e(planText(b.plan))}</span></td>
            <td class="num">${e(formatEventTime(b.created_at))}</td><td>${e(batchStatus(b))}${isActive(b) ? `<div class="track" aria-hidden="true"><span style="width:${(100 * b.finished) / b.plan.runs}%"></span></div>` : ''}</td>
            <td class="r num">${b.outcome ? `${b.outcome.survived} of ${b.outcome.runs}` : '—'}</td><td class="r num">${e(money(b.outcome?.typical))}</td><td class="r num">${e(money(b.outcome?.top_up))}</td></tr>`)
          .join('')}</tbody></table>`
      : '<p class="none">None yet. Run the fund above, then pick a run to replay it.</p>';
    publishContext(this, 'simulations', simulationsPart(s));
  }

  private async start(form: HTMLFormElement) {
    const say = (text: string, error = false) => {
      const el = this.querySelector('.message')!;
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
