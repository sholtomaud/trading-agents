/**
 * The assistant panel's logic, DOM-free: the conversation kept per tab in session storage, the
 * history sent with each question, and each reply and proposal in words.
 */
import type {
  AssistantReply,
  AssistantRequest,
  AssistantStatus,
  AssistantTurn,
  DirectiveIn_Input,
  DirectiveProposal,
  PageContext,
  TokenUsage,
  ToolCallRecord,
} from '../../../contract/types.ts';
import type { Loaded, Sent } from './api.ts';
import { scopeText, typeLabel } from './directive-form.ts';

/** At most this many turns go with a question as history. */
export const MAX_HISTORY = 20;
/** At most this many entries are kept in session storage. */
const MAX_KEPT = 100;
const KEY = 'assistant-conversation';

/** What happened to a proposal card: issued, refused by the server (422), or dismissed. */
export interface Handled {
  state: 'issued' | 'refused' | 'dismissed';
  message: string;
}

export type ChatEntry =
  | { role: 'user'; text: string }
  | { role: 'assistant'; reply: AssistantReply; handled?: Record<number, Handled> };

/** A request that got no reply from the model, as a reply with stop 'error'. Not sent as history. */
export function failedReply(state: Exclude<Sent<unknown>['state'], 'ok'>, message = ''): AssistantReply {
  const text =
    state === 'starting'
      ? 'The assistant is not running on this server (HTTP 503).'
      : state === 'invalid'
        ? `The server refused the question: ${message}`
        : state === 'missing'
          ? 'This server has no assistant (HTTP 404).'
          : 'Could not reach the agent server. Try again.';
  return { text, tool_calls: [], proposals: [], usage: { input_tokens: 0, output_tokens: 0, cache_read_tokens: 0, cost_usd: 0 }, model: '', stop: 'error' };
}

/** A reply made here for a failed request (no model answered it). */
const isLocal = (r: AssistantReply) => r.stop === 'error' && r.model === '';

/** The last MAX_HISTORY turns; a request that never reached the model is left out. */
export function historyFor(entries: ChatEntry[]): AssistantTurn[] {
  const turns: AssistantTurn[] = [];
  for (const e of entries) {
    if (e.role === 'user') turns.push({ role: 'user', text: e.text });
    else if (!isLocal(e.reply) && e.reply.text.trim()) turns.push({ role: 'assistant', text: e.reply.text });
  }
  return turns.slice(-MAX_HISTORY);
}

export function askBody(question: string, page: PageContext | null, history: AssistantTurn[]): AssistantRequest {
  return { question, page, history };
}

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

function validEntry(e: unknown): e is ChatEntry {
  const x = e as Record<string, unknown> | null;
  if (!x || typeof x !== 'object') return false;
  if (x.role === 'user') return typeof x.text === 'string';
  const r = x.reply as Record<string, unknown> | undefined;
  return x.role === 'assistant' && !!r && typeof r.text === 'string' && typeof r.stop === 'string';
}

export function loadConversation(storage: StorageLike): ChatEntry[] {
  try {
    const raw = JSON.parse(storage.getItem(KEY) ?? '[]');
    return Array.isArray(raw) ? raw.filter(validEntry) : [];
  } catch {
    return [];
  }
}

export function saveConversation(storage: StorageLike, entries: ChatEntry[]): void {
  try {
    storage.setItem(KEY, JSON.stringify(entries.slice(-MAX_KEPT)));
  } catch {
    // Storage full or blocked: the conversation lives only in the page.
  }
}

const MARKERS: Record<Exclude<AssistantReply['stop'], 'answered'>, string> = {
  refused: 'The assistant declined to answer this.',
  budget: 'Stopped: the assistant’s monthly budget is spent.',
  error: 'Error: no answer.',
  limit: 'Stopped at the tool-call limit; the answer may be incomplete.',
};

/** A marker for a reply that did not simply answer. */
export function stopMarker(stop: AssistantReply['stop']): { stop: string; text: string } | null {
  if (stop === 'answered') return null;
  return { stop, text: MARKERS[stop] ?? `Stopped: ${stop}.` };
}

const toolName = (n: string) => n.replace(/^get_/, '').replace(/_/g, ' ');

/** `Looked up: headline, treasury`; empty without tool calls. */
export function toolSummary(calls: ToolCallRecord[]): string {
  const names: string[] = [];
  for (const c of calls) {
    const n = toolName(c.name) + (c.ok ? '' : ' (failed)');
    if (!names.includes(n)) names.push(n);
  }
  return names.length ? `Looked up: ${names.join(', ')}` : '';
}

const count = new Intl.NumberFormat('en-US');
const usd = (v: number) => `$${v.toFixed(v > 0 && v < 1 ? 4 : 2)}`;

/** `$0.0123 · 1,200 in / 340 out tokens`. */
export function costText(u: TokenUsage): string {
  return `${usd(u.cost_usd)} · ${count.format(u.input_tokens)} in / ${count.format(u.output_tokens)} out tokens`;
}

export type StatusView = { enabled: false; reason: string } | { enabled: true; model: string; budget: string; over: boolean };

/** GET /api/assistant in words; a 503, 404 or no server counts as off, with the reason. */
export function statusView(r: Loaded<AssistantStatus>): StatusView {
  if (r.state === 'starting') return { enabled: false, reason: 'The assistant is not running on this server.' };
  if (r.state === 'missing') return { enabled: false, reason: 'This server has no assistant (HTTP 404).' };
  if (r.state === 'offline') return { enabled: false, reason: 'Could not reach the agent server.' };
  const s = r.data;
  if (!s.enabled) return { enabled: false, reason: s.reason?.trim() || 'The assistant is off.' };
  const spent = (s.spent_30d_usd ?? 0).toFixed(2);
  const budget =
    s.budget_monthly_usd === null || s.budget_monthly_usd === undefined
      ? `$${spent} spent in the last 30 days, no budget set`
      : `$${spent} spent of $${s.budget_monthly_usd.toFixed(2)} a month (last 30 days)`;
  return { enabled: true, model: s.model ?? 'unknown model', budget, over: !s.within_budget };
}

/** POST /api/directives body: exactly what the assistant proposed. */
export function proposalBody(p: DirectiveProposal): DirectiveIn_Input {
  const d = p.directive;
  return { type: d.type, scope_kind: d.scope_kind, scope_id: d.scope_id, params: { ...d.params }, reason: d.reason, expires_at: d.expires_at };
}

/** A proposal card's text. */
export function proposalView(p: DirectiveProposal) {
  const d = p.directive;
  return {
    type: typeLabel(d.type),
    scope: scopeText(d.scope_kind, d.scope_id),
    params: Object.entries(d.params ?? {}).map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`),
    reason: d.reason,
    explanation: p.explanation,
    expires: d.expires_at ? d.expires_at.slice(0, 10) : 'no expiry',
  };
}
