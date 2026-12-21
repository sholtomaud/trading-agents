import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { AssistantReply, DirectiveProposal, PageContext } from '../../contract/types.ts';
import {
  MAX_HISTORY,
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
} from '../src/services/assistant.ts';

const usage = { input_tokens: 1200, output_tokens: 340, cache_read_tokens: 0, cost_usd: 0.0123 };
const reply = (over: Partial<AssistantReply> = {}): AssistantReply => ({
  text: 'An answer.',
  tool_calls: [],
  proposals: [],
  usage,
  model: 'claude-x',
  stop: 'answered',
  ...over,
});

class MemoryStorage {
  data = new Map<string, string>();
  getItem(k: string) {
    return this.data.get(k) ?? null;
  }
  setItem(k: string, v: string) {
    this.data.set(k, v);
  }
}

describe('conversation', () => {
  test('history is the last 20 turns, user and assistant, without local errors', () => {
    const entries: ChatEntry[] = [];
    for (let i = 0; i < 15; i++) {
      entries.push({ role: 'user', text: `q${i}` });
      entries.push({ role: 'assistant', reply: reply({ text: `a${i}` }) });
    }
    entries.push({ role: 'user', text: 'broken' });
    entries.push({ role: 'assistant', reply: failedReply('offline') });
    const h = historyFor(entries);
    assert.strictEqual(MAX_HISTORY, 20);
    assert.strictEqual(h.length, 20);
    assert.deepStrictEqual(h.at(-1), { role: 'user', text: 'broken' });
    assert.deepStrictEqual(h.at(-2), { role: 'assistant', text: 'a14' });
  });

  test('the request carries the question, the page and the history', () => {
    const page = { path: '/ceo' } as PageContext;
    const b = askBody('What now?', page, [{ role: 'user', text: 'hi' }]);
    assert.deepStrictEqual(b, { question: 'What now?', page, history: [{ role: 'user', text: 'hi' }] });
  });

  test('saved and loaded through session storage; junk loads as empty', () => {
    const s = new MemoryStorage();
    const entries: ChatEntry[] = [{ role: 'user', text: 'q' }, { role: 'assistant', reply: reply(), handled: { 0: { state: 'issued', message: 'Issued #3' } } }];
    saveConversation(s, entries);
    assert.deepStrictEqual(loadConversation(s), entries);
    s.setItem('assistant-conversation', '{not json');
    assert.deepStrictEqual(loadConversation(s), []);
    s.setItem('assistant-conversation', JSON.stringify([{ role: 'robot' }, { role: 'user', text: 'ok' }]));
    assert.deepStrictEqual(loadConversation(s), [{ role: 'user', text: 'ok' }]);
  });
});

describe('reply view', () => {
  test('no marker for an answer; a marker for every other stop', () => {
    assert.strictEqual(stopMarker('answered'), null);
    for (const s of ['refused', 'budget', 'error', 'limit'] as const) {
      const m = stopMarker(s)!;
      assert.ok(m.text.length > 0, s);
    }
    assert.match(stopMarker('budget')!.text, /budget/i);
    assert.match(stopMarker('refused')!.text, /declined|refused/i);
  });

  test('tool calls in a line, failures marked, duplicates once', () => {
    assert.strictEqual(toolSummary([]), '');
    assert.strictEqual(
      toolSummary([
        { name: 'get_headline', summary: 'the headline', ok: true },
        { name: 'treasury', summary: 'costs', ok: true },
        { name: 'get_headline', summary: 'again', ok: true },
        { name: 'get_floor_detail', summary: 'x', ok: false },
      ]),
      'Looked up: headline, treasury, floor detail (failed)'
    );
  });

  test('cost and tokens', () => {
    assert.strictEqual(costText(usage), '$0.0123 · 1,200 in / 340 out tokens');
    assert.strictEqual(costText({ ...usage, cost_usd: 1.5 }), '$1.50 · 1,200 in / 340 out tokens');
  });

  test('a failed request becomes an error reply with the reason', () => {
    const r = failedReply('starting');
    assert.strictEqual(r.stop, 'error');
    assert.match(r.text, /not running/);
    assert.match(failedReply('invalid', 'question: too long').text, /too long/);
  });
});

describe('status', () => {
  test('disabled shows only the reason; a 503 or no server says why', () => {
    assert.deepStrictEqual(statusView({ state: 'ok', data: { enabled: false, reason: 'No API key.', model: null, budget_monthly_usd: null, spent_30d_usd: 0, within_budget: true } }), { enabled: false, reason: 'No API key.' });
    assert.match((statusView({ state: 'starting' }) as { reason: string }).reason, /not running/);
    assert.match((statusView({ state: 'offline' }) as { reason: string }).reason, /reach/);
    assert.match((statusView({ state: 'ok', data: { enabled: false, reason: null } as never }) as { reason: string }).reason, /off/);
  });

  test('enabled: the model and a budget line', () => {
    const v = statusView({ state: 'ok', data: { enabled: true, reason: null, model: 'claude-x', budget_monthly_usd: 20, spent_30d_usd: 1.234, within_budget: true } });
    assert.deepStrictEqual(v, { enabled: true, model: 'claude-x', budget: '$1.23 spent of $20.00 a month (last 30 days)', over: false });
    const n = statusView({ state: 'ok', data: { enabled: true, reason: null, model: 'm', budget_monthly_usd: null, spent_30d_usd: 0, within_budget: false } });
    assert.deepStrictEqual(n, { enabled: true, model: 'm', budget: '$0.00 spent in the last 30 days, no budget set', over: true });
  });
});

describe('proposals', () => {
  const p: DirectiveProposal = {
    directive: { type: 'solvency', scope_kind: 'fund', scope_id: null, params: { months: 6 }, reason: 'Pay the bills', expires_at: null },
    explanation: 'Runway is short.',
  };

  test('the request body is the proposed directive, unchanged', () => {
    assert.deepStrictEqual(proposalBody(p), p.directive);
    assert.notStrictEqual(proposalBody(p), p.directive);
  });

  test('shown in words', () => {
    assert.deepStrictEqual(proposalView(p), {
      type: 'Solvency',
      scope: 'The whole fund',
      params: ['months: 6'],
      reason: 'Pay the bills',
      explanation: 'Runway is short.',
      expires: 'no expiry',
    });
  });
});
