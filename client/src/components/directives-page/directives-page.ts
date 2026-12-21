import type { DirectiveBreach, DirectiveState } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { directivesPart, unavailablePart } from '../../services/page-context.ts';
import { Api } from '../../services/api.ts';
import { ceoMessage } from '../../services/ceo-view.ts';
import { DIRECTIVE_TYPES, SCOPE_KINDS, buildDirective, directiveRows, fieldsFor, type DirectiveForm } from '../../services/directive-form.ts';
import { escapeHtml as e, formatEventTime } from '../../services/format.ts';
import { messageHtml } from '../pool-markup.ts';
import pool from '../../styles/pool.css?raw';
import ceo from '../../styles/ceo.css?raw';
import template from './directives-page.html?raw';
import style from './directives-page.css?raw';

const POLL_MS = 30_000;

/**
 * Directives (GET/POST /api/directives): the list with an inline revoke confirmation, the
 * breaches, and a form to issue a typed directive.
 */
export class DirectivesPage extends BaseComponent {
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private last = '';
  private state: DirectiveState | null = null;
  /** The directive whose revoke is awaiting confirmation. */
  private confirming: number | null = null;
  private busy = false;

  constructor() {
    super(template, pool + ceo + style);
  }

  init() {
    const form = this.querySelector<HTMLFormElement>('.dr-form')!;
    form.querySelector('[name="type"]')!.innerHTML = DIRECTIVE_TYPES.map((t) => `<option value="${t.value}">${e(t.label)}</option>`).join('');
    form.querySelector('[name="scope_kind"]')!.innerHTML = SCOPE_KINDS.map((s) => `<option value="${s.value}">${e(s.label)}</option>`).join('');
    this.renderParams();
    this.delegate('change', '[name="type"]', () => this.renderParams());
    this.delegate('change', '[name="scope_kind"]', () => this.renderScope());
    form.addEventListener('submit', (ev) => {
      ev.preventDefault();
      void this.submit();
    });
    this.delegate('click', 'button[data-revoke]', (_ev, el) => {
      this.confirming = Number(el.dataset.revoke);
      this.renderList();
      this.querySelector<HTMLElement>(`button[data-confirm="${this.confirming}"]`)?.focus();
    });
    this.delegate('click', 'button[data-cancel]', () => {
      const id = this.confirming;
      this.confirming = null;
      this.renderList();
      this.querySelector<HTMLElement>(`button[data-revoke="${id}"]`)?.focus();
    });
    this.delegate('click', 'button[data-confirm]', (_ev, el) => void this.revoke(Number(el.dataset.confirm)));
  }

  connected() {
    this.last = '';
    void this.load();
    this.timer = setInterval(() => void this.load(), POLL_MS);
  }

  disconnectedCallback() {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
  }

  private async load(force = false) {
    const r = await this.api.directives();
    const key = JSON.stringify(r);
    if (key === this.last && !force) return;
    this.last = key;
    const content = this.querySelector<HTMLElement>('.content')!;
    const notice = this.querySelector('.notice')!;
    if (r.state !== 'ok') {
      content.hidden = true;
      const m = ceoMessage(r.state, 'directives');
      notice.innerHTML = messageHtml(m);
      publishContext(this, 'directives', unavailablePart(m));
      return;
    }
    notice.innerHTML = '';
    content.hidden = false;
    this.state = r.data;
    this.renderList();
    this.renderBreaches(r.data.breaches);
    publishContext(this, 'directives', directivesPart(r.data));
  }

  private renderList() {
    if (!this.state) return;
    const rows = directiveRows(this.state.directives);
    const table = this.querySelector('.dr-list')!;
    if (!rows.length) {
      table.innerHTML = '<tbody><tr><td class="none">No directives yet. Issue one below.</td></tr></tbody>';
      return;
    }
    table.innerHTML =
      '<thead><tr><th scope="col">#</th><th scope="col">Type</th><th scope="col">Scope</th><th scope="col">What it does</th><th scope="col">Reason</th>' +
      '<th scope="col">Issued</th><th scope="col">Expires</th><th scope="col">Enforcement</th><th scope="col">State</th><th scope="col"><span class="sr">Actions</span></th></tr></thead><tbody>' +
      rows
        .map((r) => {
          let action = '';
          if (r.active) {
            action =
              this.confirming === r.id
                ? `<span class="confirm"><span>Revoke #${r.id}?</span><button type="button" class="danger" data-confirm="${r.id}">Yes, revoke</button><button type="button" data-cancel="${r.id}">Cancel</button></span>`
                : `<button type="button" data-revoke="${r.id}" aria-label="Revoke directive #${r.id}">Revoke</button>`;
          }
          return `<tr data-id="${r.id}" class="${r.active ? 'active' : 'revoked'}"><td class="num">${r.id}</td><td>${e(r.type)}</td><td>${e(r.scope)}</td>
            <td>${e(r.summary)}</td><td class="reason">${e(r.reason)}</td><td class="num">${e(r.issued)}</td><td class="num">${e(r.expires)}</td>
            <td>${e(r.enforcement)}</td><td class="state${r.active ? ' active' : ''}">${e(r.state)}</td><td>${action}</td></tr>`;
        })
        .join('') +
      '</tbody>';
  }

  private renderBreaches(breaches: DirectiveBreach[]) {
    this.querySelector('.dr-breaches')!.innerHTML = breaches.length
      ? `<ul class="breach-list" aria-label="Breaches">${breaches
          .map(
            (b) =>
              `<li class="${b.cleared_at ? 'cleared' : 'open'}"><time datetime="${e(b.ts)}">${e(formatEventTime(b.ts))}</time>Directive #${b.directive_id}: ${e(b.message)}` +
              `${b.cleared_at ? ` <span class="muted">(cleared ${e(formatEventTime(b.cleared_at))})</span>` : ' <strong class="down">open</strong>'}</li>`
          )
          .join('')}</ul>`
      : '<p class="none">No breaches recorded.</p>';
  }

  private async revoke(id: number) {
    if (this.busy) return;
    this.busy = true;
    const msg = this.querySelector<HTMLElement>('.dr-revoke-message')!;
    this.querySelector<HTMLButtonElement>(`button[data-confirm="${id}"]`)?.setAttribute('disabled', '');
    const r = await this.api.revokeDirective(id);
    this.busy = false;
    this.confirming = null;
    if (r.state === 'ok') {
      msg.className = 'dr-revoke-message ok';
      msg.textContent = `Directive #${id} revoked. It stops applying from the next decision point.`;
      await this.load(true);
    } else {
      msg.className = 'dr-revoke-message error';
      msg.textContent =
        r.state === 'invalid' ? r.message : r.state === 'missing' ? `There is no directive #${id}.` : 'Could not revoke: the server could not be reached or is not ready.';
      this.renderList();
    }
  }

  private renderParams() {
    const form = this.querySelector<HTMLFormElement>('.dr-form')!;
    const type = (form.querySelector('[name="type"]') as HTMLSelectElement).value;
    const spec = DIRECTIVE_TYPES.find((t) => t.value === type);
    this.querySelector('.type-help')!.textContent = spec?.help ?? '';
    this.querySelector('.params')!.innerHTML = fieldsFor(type)
      .map((f) => {
        const name = `param:${f.name}`;
        const id = `dr-p-${f.name}`;
        const described = `aria-describedby="${id}-help ${id}-err"`;
        const input =
          f.kind === 'textarea'
            ? `<textarea id="${id}" name="${name}" rows="2" ${described}></textarea>`
            : `<input id="${id}" name="${name}" ${described} ${f.kind === 'number' ? `type="number" inputmode="decimal" step="${f.step ?? 'any'}"` : 'type="text" autocomplete="off"'}${f.placeholder ? ` placeholder="${e(f.placeholder)}"` : ''} />`;
        return `<div class="field${f.kind === 'textarea' ? ' wide' : ''}"><label for="${id}">${e(f.label)}</label>${input}<span class="help" id="${id}-help">${e(f.help)}</span><span class="err" id="${id}-err" data-for="${e(f.name)}"></span></div>`;
      })
      .join('');
    this.renderScope();
  }

  private renderScope() {
    const form = this.querySelector<HTMLFormElement>('.dr-form')!;
    const kind = (form.querySelector('[name="scope_kind"]') as HTMLSelectElement).value;
    form.querySelector<HTMLElement>('.scope-id')!.hidden = kind === 'fund';
  }

  private readForm(): DirectiveForm {
    const form = this.querySelector<HTMLFormElement>('.dr-form')!;
    const data = new FormData(form);
    const params: Record<string, string> = {};
    for (const [k, v] of data) if (k.startsWith('param:')) params[k.slice(6)] = String(v);
    const str = (k: string) => String(data.get(k) ?? '');
    return { type: str('type'), scope_kind: str('scope_kind'), scope_id: str('scope_id'), params, reason: str('reason'), expires: str('expires') };
  }

  private showErrors(errors: Record<string, string>) {
    const form = this.querySelector<HTMLFormElement>('.dr-form')!;
    for (const el of form.querySelectorAll<HTMLElement>('.err')) el.textContent = errors[el.dataset.for!] ?? '';
    for (const el of form.querySelectorAll<HTMLElement>('input, select, textarea')) {
      const name = (el as HTMLInputElement).name.replace(/^param:/, '');
      if (errors[name]) el.setAttribute('aria-invalid', 'true');
      else el.removeAttribute('aria-invalid');
    }
  }

  private async submit() {
    if (this.busy) return;
    const msg = this.querySelector<HTMLElement>('.form-message')!;
    const built = buildDirective(this.readForm(), new Date());
    if (!built.ok) {
      this.showErrors(built.errors);
      msg.className = 'form-message error';
      msg.textContent = 'Check the highlighted fields.';
      this.querySelector<HTMLElement>('.dr-form [aria-invalid="true"]')?.focus();
      return;
    }
    this.showErrors({});
    this.busy = true;
    const button = this.querySelector<HTMLButtonElement>('.dr-form button[type="submit"]')!;
    button.disabled = true;
    msg.className = 'form-message';
    msg.textContent = 'Issuing…';
    const r = await this.api.issueDirective(built.body);
    this.busy = false;
    button.disabled = false;
    if (r.state === 'ok') {
      msg.className = 'form-message ok';
      msg.textContent = `Directive #${r.data.id} issued: ${r.data.summary}. It applies from the next decision point.`;
      const form = this.querySelector<HTMLFormElement>('.dr-form')!;
      for (const el of form.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>('input, textarea')) el.value = '';
      await this.load(true);
    } else {
      msg.className = 'form-message error';
      msg.textContent =
        r.state === 'invalid'
          ? `The server refused it: ${r.message}`
          : r.state === 'starting'
            ? 'The treasury is not running yet, so directives cannot be issued. Try again shortly.'
            : 'Could not reach the server. Nothing was issued.';
    }
  }
}

customElements.define('directives-page', DirectivesPage);
