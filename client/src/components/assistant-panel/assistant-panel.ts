import type { AssistantReply, DirectiveProposal } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import {
  askBody,
  costText,
  failedReply,
  historyFor,
  loadConversation,
  proposalBody,
  proposalView,
  saveConversation,
  statusView,
  stopMarker,
  toolSummary,
  type ChatEntry,
  type StatusView,
} from '../../services/assistant.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { currentPageContext } from '../../services/page-context-dom.ts';
import { formatAssistantText } from '../../services/safe-format.ts';
import template from './assistant-panel.html?raw';
import style from './assistant-panel.css?raw';

const PAGE_QUESTION = 'What does this page tell me?';

/**
 * The assistant side panel, on every page (main.ts adds it to the body). Any element with
 * `data-assistant-toggle` (the header's Ask button) opens and closes it; Escape closes it. Each
 * question goes with the page's context (page-context-dom.ts). The assistant can only propose
 * directives: one is issued only when the CEO clicks Issue directive on its card.
 */
export class AssistantPanel extends BaseComponent {
  private readonly api = new Api(document.baseURI);
  private entries: ChatEntry[] = [];
  private status: StatusView | null = null;
  private busy = false;
  /** Not kept: a failed issue (no server) leaves the buttons so it can be tried again. */
  private readonly notes = new Map<string, string>();

  private readonly onClick = (ev: Event) => {
    const t = (ev.target as Element | null)?.closest?.('[data-assistant-toggle]');
    if (t) this.toggle();
  };
  private readonly onKey = (ev: KeyboardEvent) => {
    if (ev.key === 'Escape' && this.isOpen) {
      ev.preventDefault();
      this.close();
    }
  };

  constructor() {
    super(template, style);
  }

  init() {
    this.entries = loadConversation(sessionStorage);
    this.delegate('click', '.ap-close', () => this.close());
    this.delegate('click', '.ap-page', () => void this.ask(PAGE_QUESTION));
    this.delegate('click', '.ap-clear', () => {
      this.entries = [];
      this.notes.clear();
      saveConversation(sessionStorage, this.entries);
      this.renderLog();
    });
    this.delegate('submit', 'form', (ev) => {
      ev.preventDefault();
      void this.ask(this.textarea.value);
    });
    this.delegate('keydown', 'textarea', (ev) => {
      const k = ev as KeyboardEvent;
      if (k.key === 'Enter' && !k.shiftKey && !k.isComposing) {
        k.preventDefault();
        void this.ask(this.textarea.value);
      }
    });
    this.delegate('click', '[data-issue]', (_ev, el) => void this.issue(el.dataset.issue!));
    this.delegate('click', '[data-dismiss]', (_ev, el) => this.dismiss(el.dataset.dismiss!));
  }

  connected() {
    document.addEventListener('click', this.onClick);
    document.addEventListener('keydown', this.onKey);
  }

  disconnectedCallback() {
    document.removeEventListener('click', this.onClick);
    document.removeEventListener('keydown', this.onKey);
  }

  private get aside() {
    return this.querySelector<HTMLElement>('.ap')!;
  }

  private get textarea() {
    return this.querySelector<HTMLTextAreaElement>('textarea')!;
  }

  get isOpen(): boolean {
    return !this.aside.hidden;
  }

  toggle() {
    if (this.isOpen) this.close();
    else this.open();
  }

  open() {
    this.aside.hidden = false;
    document.documentElement.classList.add('assistant-open');
    this.setExpanded(true);
    this.renderLog();
    void this.loadStatus();
    this.querySelector<HTMLElement>('.ap-close')!.focus();
  }

  close() {
    this.aside.hidden = true;
    document.documentElement.classList.remove('assistant-open');
    this.setExpanded(false);
    document.querySelector<HTMLElement>('[data-assistant-toggle]')?.focus();
  }

  private setExpanded(v: boolean) {
    for (const b of document.querySelectorAll('[data-assistant-toggle]')) b.setAttribute('aria-expanded', String(v));
  }

  private async loadStatus() {
    const v = statusView(await this.api.assistantStatus());
    this.status = v;
    const box = this.querySelector('.ap-status')!;
    const body = this.querySelector<HTMLElement>('.ap-body')!;
    if (!v.enabled) {
      box.innerHTML = `<span data-testid="assistant-reason">${e(v.reason)}</span>`;
      body.hidden = true;
      return;
    }
    box.innerHTML = `<span class="model" data-testid="assistant-model">${e(v.model)}</span> · <span data-testid="assistant-budget"${v.over ? ' class="over"' : ''}>${e(v.budget)}${v.over ? ' · over budget' : ''}</span>`;
    body.hidden = false;
    this.renderBusy();
  }

  private async ask(raw: string) {
    const question = raw.trim();
    if (!question || this.busy || !this.status?.enabled) return;
    const history = historyFor(this.entries);
    this.entries.push({ role: 'user', text: question });
    this.textarea.value = '';
    this.busy = true;
    this.save();
    this.renderBusy();
    const r = await this.api.ask(askBody(question, currentPageContext(), history));
    const reply: AssistantReply = r.state === 'ok' ? r.data : failedReply(r.state, r.state === 'invalid' ? r.message : '');
    this.entries.push({ role: 'assistant', reply });
    this.busy = false;
    this.save();
    this.renderBusy();
  }

  private proposalAt(key: string): { entry: Extract<ChatEntry, { role: 'assistant' }>; index: number; p: DirectiveProposal } | null {
    const [i, j] = key.split(':').map(Number);
    const entry = this.entries[i];
    if (!entry || entry.role !== 'assistant') return null;
    const p = entry.reply.proposals?.[j];
    return p ? { entry, index: j, p } : null;
  }

  private async issue(key: string) {
    const found = this.proposalAt(key);
    if (!found || found.entry.handled?.[found.index]) return;
    const button = this.querySelector<HTMLButtonElement>(`[data-issue="${key}"]`);
    if (button) button.disabled = true;
    const r = await this.api.issueDirective(proposalBody(found.p));
    this.notes.delete(key);
    if (r.state === 'ok') {
      found.entry.handled = { ...found.entry.handled, [found.index]: { state: 'issued', message: `Issued directive #${r.data.id}: ${r.data.summary}` } };
    } else if (r.state === 'invalid') {
      found.entry.handled = { ...found.entry.handled, [found.index]: { state: 'refused', message: `Not issued. The server refused it: ${r.message}` } };
    } else {
      this.notes.set(key, r.state === 'starting' ? 'Not issued: the treasury is not running yet. Try again later.' : 'Not issued: could not reach the server. Try again.');
    }
    this.save();
    this.renderLog();
  }

  private dismiss(key: string) {
    const found = this.proposalAt(key);
    if (!found || found.entry.handled?.[found.index]) return;
    found.entry.handled = { ...found.entry.handled, [found.index]: { state: 'dismissed', message: 'Dismissed. Nothing was issued.' } };
    this.save();
    this.renderLog();
  }

  private save() {
    saveConversation(sessionStorage, this.entries);
  }

  private renderBusy() {
    this.querySelector<HTMLElement>('.ap-busy')!.hidden = !this.busy;
    for (const b of this.querySelectorAll<HTMLButtonElement>('.ap-form button:not(.ap-clear)')) b.disabled = this.busy;
    this.textarea.setAttribute('aria-busy', String(this.busy));
    this.renderLog();
  }

  private renderLog() {
    const log = this.querySelector('.ap-log')!;
    log.innerHTML = this.entries.map((x, i) => entryHtml(x, i, this.notes)).join('');
    log.scrollTop = log.scrollHeight;
  }
}

function entryHtml(x: ChatEntry, i: number, notes: Map<string, string>): string {
  if (x.role === 'user') {
    return `<li class="user"><span class="who">You</span><p>${e(x.text)}</p></li>`;
  }
  const r = x.reply;
  const marker = stopMarker(r.stop);
  const tools = toolSummary(r.tool_calls ?? []);
  const toolTitle = (r.tool_calls ?? []).map((c) => c.summary).join('; ');
  const cost = r.model ? `<p class="meta" data-testid="reply-cost">${e(costText(r.usage))}</p>` : '';
  return `<li class="assistant" data-stop="${e(r.stop)}"><span class="who">Assistant</span>
    <div class="text">${formatAssistantText(r.text)}</div>
    ${marker ? `<p class="marker stop-${e(marker.stop)}" data-testid="stop-marker">${e(marker.text)}</p>` : ''}
    ${tools ? `<p class="meta" data-testid="tool-calls" title="${e(toolTitle)}">${e(tools)}</p>` : ''}
    ${cost}
    ${(r.proposals ?? []).map((p, j) => proposalHtml(p, `${i}:${j}`, x.handled?.[j], notes.get(`${i}:${j}`))).join('')}</li>`;
}

function proposalHtml(p: DirectiveProposal, key: string, handled: { state: string; message: string } | undefined, note: string | undefined): string {
  const v = proposalView(p);
  const params = v.params.length ? v.params.map(e).join('<br>') : 'none';
  const buttons = handled
    ? `<p class="result ${e(handled.state)}" data-testid="proposal-result">${e(handled.message)}</p>`
    : `<div class="buttons"><button type="button" class="primary" data-issue="${key}">Issue directive</button><button type="button" data-dismiss="${key}">Dismiss</button></div>` +
      (note ? `<p class="result refused" data-testid="proposal-result">${e(note)}</p>` : '');
  return `<section class="proposal" aria-label="Proposed directive: ${e(v.type)}">
    <h3>Proposed directive: ${e(v.type)}</h3>
    <dl><dt>Scope</dt><dd>${e(v.scope)}</dd><dt>Parameters</dt><dd>${params}</dd><dt>Reason</dt><dd>${e(v.reason)}</dd><dt>Expires</dt><dd>${e(v.expires)}</dd></dl>
    <p class="why">${e(v.explanation)}</p>${buttons}</section>`;
}

customElements.define('assistant-panel', AssistantPanel);
