import { test, describe } from 'node:test';
import assert from 'node:assert';
import { Api } from '../src/services/api.ts';

function fakeFetch(responses: Record<string, { status: number; body: unknown }>) {
  const calls: { url: string; method: string; body: unknown }[] = [];
  const fetch = async (url: string, init?: { method?: string; body?: string }) => {
    const method = init?.method ?? 'GET';
    calls.push({ url, method, body: init?.body === undefined ? undefined : JSON.parse(init.body) });
    const r = responses[`${method} ${url}`];
    if (!r) throw new TypeError('Failed to fetch');
    return { ok: r.status >= 200 && r.status < 300, status: r.status, json: async () => r.body };
  };
  return { fetch, calls };
}

describe('Api: the assistant', () => {
  test('status, ask and tools', async () => {
    const f = fakeFetch({
      'GET http://h/app/api/assistant': { status: 200, body: { enabled: false, reason: 'no key' } },
      'POST http://h/app/api/assistant': { status: 200, body: { text: 'hi', stop: 'answered' } },
      'GET http://h/app/api/tools': { status: 200, body: [{ name: 'headline' }] },
    });
    const api = new Api('http://h/app/', f.fetch);
    assert.deepStrictEqual(await api.assistantStatus(), { state: 'ok', data: { enabled: false, reason: 'no key' } });
    assert.deepStrictEqual(await api.ask({ question: 'q', page: null, history: [] }), { state: 'ok', data: { text: 'hi', stop: 'answered' } });
    assert.deepStrictEqual(f.calls[1].body, { question: 'q', page: null, history: [] });
    assert.deepStrictEqual(await api.tools(), { state: 'ok', data: [{ name: 'headline' }] });
  });

  test('503 is starting, 422 invalid with the reason, a network error offline', async () => {
    const f = fakeFetch({
      'GET http://h/api/assistant': { status: 503, body: { detail: 'the assistant is not running' } },
      'POST http://h/api/assistant': { status: 422, body: { detail: [{ loc: ['body', 'question'], msg: 'Field required' }] } },
    });
    const api = new Api('http://h/', f.fetch);
    assert.deepStrictEqual(await api.assistantStatus(), { state: 'starting' });
    assert.deepStrictEqual(await api.ask({ question: '' }), { state: 'invalid', message: 'question: Field required' });
    assert.deepStrictEqual(await api.tools(), { state: 'offline' });
  });
});
