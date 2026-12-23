import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import { flowAmount, flowsHtml, ownerAt, ownerHtml } from '../../services/owner-view.ts';
import template from './owner-answers.html?raw';
import style from './owner-answers.css?raw';

const POLL_MS = 30_000;

/**
 * The owner's money questions at the top of the CEO page (GET /api/owner): what the fund started with, what
 * it is worth, whether to put more in, whether it can pay the owner's salary and whether it is trading.
 * The fund pays costs, salary and owner money in the simulation as it will in production. The form records
 * money put in or taken out (POST /api/capital). Hidden while the treasury is unavailable.
 */
export class OwnerAnswers extends BaseComponent {
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private last = '';
  private readonly onSubmit = (ev: Event) => {
    ev.preventDefault();
    void this.record();
  };

  constructor() {
    super(template, style);
  }

  init() {
    this.querySelector('form')!.addEventListener('submit', this.onSubmit);
  }

  connected() {
    this.last = '';
    this.hidden = true;
    void this.load();
    this.timer = setInterval(() => void this.load(), POLL_MS);
  }

  disconnectedCallback() {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
  }

  private async load() {
    const r = await this.api.owner();
    const key = JSON.stringify(r.state === 'ok' ? [r.data.answers, r.data.flows, r.data.as_of] : r.state);
    if (key === this.last) return;
    this.last = key;
    this.hidden = r.state !== 'ok';
    if (r.state !== 'ok') return;
    this.querySelector('.owner-body')!.innerHTML = ownerHtml(r.data.answers);
    this.querySelector('.flows')!.innerHTML = flowsHtml(r.data.flows);
    this.querySelector('[data-testid="owner-at"]')!.textContent = ownerAt(r.data.as_of);
  }

  private async record() {
    const form = this.querySelector('form')!;
    const message = this.querySelector('.flow-message')!;
    const data = new FormData(form);
    const amount = flowAmount(data.get('kind') === 'out' ? 'out' : 'in', String(data.get('amount') ?? ''));
    if (!amount.ok) {
      message.textContent = amount.message;
      return;
    }
    const button = form.querySelector('button')!;
    button.disabled = true;
    const r = await this.api.addCapital({ usd: amount.usd, note: String(data.get('note') ?? '') });
    button.disabled = false;
    if (r.state === 'ok') {
      message.textContent = `Recorded ${amount.usd > 0 ? 'money in' : 'money out'}. The answers above now include it.`;
      form.reset();
      this.last = '';
      await this.load();
    } else {
      message.textContent = r.state === 'invalid' ? r.message : 'Not recorded: the server could not be reached.';
    }
  }
}

customElements.define('owner-answers', OwnerAnswers);
