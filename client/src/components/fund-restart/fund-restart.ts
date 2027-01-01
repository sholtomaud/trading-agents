import type { FundStart } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import { confirmText, earlierHtml, readStart, startedText, totalText, type StartField } from '../../services/fund-start-view.ts';
import template from './fund-restart.html?raw';
import style from './fund-restart.css?raw';

/**
 * Starts the fund again with new amounts, counted from a past close (GET and POST /api/fund/start), and lists
 * the funds before it. The first press asks, the second sends. The `open` attribute unfolds the form. Hidden
 * while the server cannot be reached.
 */
export class FundRestart extends BaseComponent {
  private readonly api = new Api(document.baseURI);
  private state: FundStart | null = null;
  private asked = false;

  constructor() {
    super(template, style);
  }

  init() {
    this.hidden = true;
    this.form.addEventListener('submit', (ev) => {
      ev.preventDefault();
      ev.stopPropagation(); // the settings page saves every other form
      void this.submit();
    });
    this.form.addEventListener('input', () => {
      this.ask(false);
      this.say('', '');
      this.total();
    });
    this.querySelector('[data-cancel]')!.addEventListener('click', () => {
      this.ask(false);
      this.say('', '');
    });
  }

  connected() {
    void this.load();
  }

  private get form() {
    return this.querySelector('form')!;
  }

  private async load() {
    const r = await this.api.fundStart();
    this.hidden = r.state !== 'ok';
    if (r.state !== 'ok') return;
    this.show(r.data);
    if (this.hasAttribute('open')) {
      this.querySelector('details')!.open = true;
      this.scrollIntoView({ block: 'start' });
      this.input('directional').focus({ preventScroll: true });
    }
  }

  private show(s: FundStart) {
    this.state = s;
    this.querySelector('[data-testid="started"]')!.textContent = startedText(s);
    this.querySelector('.earlier')!.innerHTML = earlierHtml(s.earlier);
    this.input('directional').value = String(s.directional);
    this.input('market_neutral').value = String(s.market_neutral);
    const start = this.input('start');
    start.min = s.earliest ?? '';
    start.max = s.latest ?? '';
    start.value = s.latest ?? '';
    this.total();
  }

  private input(name: StartField) {
    return this.form.querySelector<HTMLInputElement>(`[name="${name}"]`)!;
  }

  private total() {
    this.querySelector('[data-testid="total"]')!.textContent = totalText(this.input('directional').value, this.input('market_neutral').value);
  }

  private say(tone: '' | 'ok' | 'error', text: string) {
    const m = this.querySelector<HTMLElement>('.message')!;
    m.dataset.tone = tone;
    m.textContent = text;
  }

  private ask(on: boolean) {
    this.asked = on;
    this.querySelector('button[type="submit"]')!.textContent = on ? 'Yes, start again' : 'Start again';
    this.querySelector<HTMLElement>('[data-cancel]')!.hidden = !on;
  }

  private async submit() {
    const button = this.querySelector<HTMLButtonElement>('button[type="submit"]')!;
    if (!this.state || button.disabled) return;
    const fields: StartField[] = ['directional', 'market_neutral', 'start'];
    const read = readStart(Object.fromEntries(fields.map((f) => [f, this.input(f).value])) as Record<StartField, string>, this.state);
    for (const f of fields) {
      const error = read.ok ? undefined : read.errors[f];
      this.querySelector(`#restart-${f}-err`)!.textContent = error ?? '';
      if (error) this.input(f).setAttribute('aria-invalid', 'true');
      else this.input(f).removeAttribute('aria-invalid');
    }
    if (!read.ok) {
      this.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
      return;
    }
    if (!this.asked) {
      this.ask(true);
      this.say('', confirmText(read.body));
      return;
    }
    button.disabled = true;
    const r = await this.api.startFund(read.body);
    button.disabled = false;
    this.ask(false);
    if (r.state !== 'ok') {
      this.say('error', r.state === 'invalid' ? r.message : 'Could not reach the server. Nothing was changed.');
      return;
    }
    this.show(r.data);
    this.say('ok', 'Started again. Every page now counts from here.');
  }
}

customElements.define('fund-restart', FundRestart);
