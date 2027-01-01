import type { SettingField, SettingGroup, SettingsState } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { settingsPart, unavailablePart } from '../../services/page-context.ts';
import { Api } from '../../services/api.ts';
import { ceoMessage } from '../../services/ceo-view.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { inputType, readGroup, savedText, startingValues, suggestedValues, type Raw, type SettingValue } from '../../services/settings-form.ts';
import { messageHtml } from '../pool-markup.ts';
import '../fund-restart/fund-restart.ts';
import pool from '../../styles/pool.css?raw';
import ceo from '../../styles/ceo.css?raw';
import template from './settings-page.html?raw';
import style from './settings-page.css?raw';

const RETRY_MS = 10_000;

/**
 * The owner's settings as forms (GET /api/settings, POST /api/settings/{group}), one per group. It
 * loads once, so nothing overwrites what is being typed; `?form=costs` opens at that form
 * and `?form=start` at starting the fund again (fund-restart).
 */
export class SettingsPage extends BaseComponent {
  /** Set by the router. */
  query: Record<string, string> = {};
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setTimeout> | null = null;
  private groups: SettingGroup[] = [];

  constructor() {
    super(template, pool + ceo + style);
  }

  init() {
    this.addEventListener('submit', (ev) => {
      ev.preventDefault();
      void this.save(ev.target as HTMLFormElement);
    });
    this.delegate('click', 'button[data-suggest]', (_ev, el) => {
      const form = el.closest('form')!;
      const g = this.group(form);
      this.fill(form, suggestedValues(g));
      this.showErrors(form, {});
      this.say(form, '', 'Suggested values filled in. Save to use them.');
    });
  }

  connected() {
    this.querySelector('fund-restart')!.toggleAttribute('open', this.query.form === 'start');
    if (!this.groups.length) void this.load();
  }

  disconnectedCallback() {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
  }

  private group(form: HTMLFormElement): SettingGroup {
    return this.groups.find((g) => g.key === form.dataset.group)!;
  }

  private async load() {
    const r = await this.api.settings();
    const notice = this.querySelector('.notice')!;
    if (r.state !== 'ok') {
      const m = ceoMessage(r.state, 'settings');
      notice.innerHTML = messageHtml(m);
      publishContext(this, 'settings', unavailablePart(m));
      if (this.isConnected) this.timer = setTimeout(() => void this.load(), RETRY_MS);
      return;
    }
    notice.innerHTML = '';
    this.render(r.data);
  }

  private render(s: SettingsState) {
    this.groups = s.groups;
    const content = this.querySelector<HTMLElement>('.content')!;
    content.innerHTML = s.groups.map(groupHtml).join('');
    content.hidden = false;
    for (const form of content.querySelectorAll('form')) this.fill(form, startingValues(this.group(form)).values);
    publishContext(this, 'settings', settingsPart(s));
    const wanted = content.querySelector<HTMLFormElement>(`form[data-group="${CSS.escape(this.query.form ?? '')}"]`);
    if (wanted) {
      wanted.closest('section')!.scrollIntoView({ block: 'start' });
      wanted.querySelector<HTMLElement>('input, select')?.focus({ preventScroll: true });
    }
  }

  private inputs(form: HTMLFormElement) {
    return form.querySelectorAll<HTMLInputElement | HTMLSelectElement>('[name]');
  }

  private fill(form: HTMLFormElement, values: Record<string, SettingValue>) {
    for (const el of this.inputs(form)) {
      const v = values[el.name];
      if (el instanceof HTMLInputElement && el.type === 'checkbox') el.checked = v === true;
      else el.value = String(v ?? '');
    }
  }

  private read(form: HTMLFormElement): Record<string, Raw> {
    return Object.fromEntries(
      [...this.inputs(form)].map((el) => [el.name, el instanceof HTMLInputElement && el.type === 'checkbox' ? el.checked : el.value])
    );
  }

  private showErrors(form: HTMLFormElement, errors: Record<string, string>) {
    for (const el of this.inputs(form)) {
      form.querySelector(`#${el.id}-err`)!.textContent = errors[el.name] ?? '';
      if (errors[el.name]) el.setAttribute('aria-invalid', 'true');
      else el.removeAttribute('aria-invalid');
    }
  }

  private say(form: HTMLFormElement, tone: '' | 'ok' | 'error', text: string) {
    const msg = form.querySelector('.form-message')!;
    msg.className = `form-message ${tone}`.trim();
    msg.textContent = text;
  }

  private async save(form: HTMLFormElement) {
    const g = this.group(form);
    const button = form.querySelector<HTMLButtonElement>('button[type="submit"]')!;
    if (button.disabled) return;
    const read = readGroup(g, this.read(form));
    this.showErrors(form, read.ok ? {} : read.errors);
    if (!read.ok) {
      this.say(form, 'error', 'Check the highlighted fields.');
      form.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
      return;
    }
    button.disabled = true;
    this.say(form, '', 'Saving…');
    const r = await this.api.saveSettings(g.key, read.values);
    button.disabled = false;
    if (r.state !== 'ok') {
      this.say(form, 'error', r.state === 'invalid' ? r.message : 'Could not reach the server. Nothing was saved.');
      return;
    }
    this.groups = this.groups.map((x) => (x.key === g.key ? r.data : x));
    form.querySelector('.saved')!.textContent = savedText(r.data);
    form.querySelector<HTMLElement>('.restart')!.hidden = !r.data.needs_restart;
    this.say(form, 'ok', `${g.title} saved.`);
    publishContext(this, 'settings', settingsPart({ groups: this.groups }));
  }
}

function fieldHtml(g: SettingGroup, f: SettingField): string {
  const id = `st-${g.key}-${f.key}`;
  const attrs = `id="${id}" name="${e(f.key)}" aria-describedby="${id}-help ${id}-err"`;
  const help = `<span class="help" id="${id}-help">${e(f.help)}</span><span class="err" id="${id}-err"></span>`;
  const type = inputType(f.kind);
  if (type === 'checkbox') {
    return `<div class="field check"><label for="${id}"><input type="checkbox" ${attrs} />${e(f.label)}</label>${help}</div>`;
  }
  const input =
    type === 'select'
      ? `<select ${attrs}>${f.options.map((o) => `<option>${e(o)}</option>`).join('')}</select>`
      : `<input type="${type}" ${attrs} autocomplete="off"${type === 'number' ? ` inputmode="decimal" step="${f.step ?? 'any'}" min="${f.min ?? ''}" max="${f.max ?? ''}"` : ''} />`;
  const unit = f.unit ? `<span class="unit">${e(f.unit)}</span>` : '';
  return `<div class="field"><label for="${id}">${e(f.label)}</label><div class="entry">${input}${unit}</div>${help}</div>`;
}

function groupHtml(g: SettingGroup): string {
  const title = `st-${g.key}-title`;
  return `<section class="panel"><form novalidate data-group="${e(g.key)}" aria-labelledby="${title}">
    <div><h2 class="section-title" id="${title}">${e(g.title)}</h2><p class="lead">${e(g.help)}</p></div>
    <p class="saved" data-testid="saved">${e(savedText(g))}</p>
    <p class="banner warn restart"${g.needs_restart ? '' : ' hidden'}><strong>Restart to finish.</strong> The lab switches when the app restarts: run <code>make up</code>.</p>
    <div class="grid">${g.fields.map((f) => fieldHtml(g, f)).join('')}</div>
    <div class="actions"><button type="submit" class="primary">Save ${e(g.title.toLowerCase())}</button>
      <button type="button" data-suggest>Fill in suggested values</button>
      <span class="form-message" role="status"></span></div>
    <p class="saved">${e(g.applies)}</p>
  </form></section>`;
}

customElements.define('settings-page', SettingsPage);
