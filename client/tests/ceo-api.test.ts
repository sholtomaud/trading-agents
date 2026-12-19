import { test, describe } from 'node:test';
import assert from 'node:assert';
import { Api } from '../src/services/api.ts';

interface Call {
  url: string;
  method: string;
  body: unknown;
}

/** Answers by `METHOD url`; an unknown request fails like a network error. */
function fakeFetch(responses: Record<string, { status: number; body: unknown }>) {
  const calls: Call[] = [];
  const fetch = async (url: string, init?: { method?: string; headers?: Record<string, string>; body?: string }) => {
    const method = init?.method ?? 'GET';
    calls.push({ url, method, body: init?.body === undefined ? undefined : JSON.parse(init.body) });
    const r = responses[`${method} ${url}`];
    if (!r) throw new TypeError('Failed to fetch');
    return { ok: r.status >= 200 && r.status < 300, status: r.status, json: async () => r.body };
  };
  return { fetch, calls };
}

const ok = (body: unknown) => ({ status: 200, body });

describe('Api: the CEO view', () => {
  test('GET paths resolve against the base URL and come back as ok', async () => {
    const f = fakeFetch({
      'GET http://h/app/api/headline': ok({ indicators: [] }),
      'GET http://h/app/api/treasury': ok({ nav: 1 }),
      'GET http://h/app/api/runway': ok({ latest: null, history: [] }),
      'GET http://h/app/api/alerts?open_only=true': ok([{ id: 1 }]),
      'GET http://h/app/api/alerts?open_only=false': ok([{ id: 1 }, { id: 2 }]),
      'GET http://h/app/api/directives': ok({ directives: [], breaches: [] }),
      'GET http://h/app/api/glossary': ok([{ key: 'runway' }]),
    });
    const api = new Api('http://h/app/', f.fetch);
    assert.deepStrictEqual(await api.headline(), { state: 'ok', data: { indicators: [] } });
    assert.deepStrictEqual(await api.treasury(), { state: 'ok', data: { nav: 1 } });
    assert.deepStrictEqual(await api.runway(), { state: 'ok', data: { latest: null, history: [] } });
    assert.deepStrictEqual(await api.alerts({ openOnly: true }), { state: 'ok', data: [{ id: 1 }] });
    assert.deepStrictEqual(await api.alerts(), { state: 'ok', data: [{ id: 1 }, { id: 2 }] });
    assert.deepStrictEqual(await api.directives(), { state: 'ok', data: { directives: [], breaches: [] } });
    assert.deepStrictEqual(await api.glossary(), { state: 'ok', data: [{ key: 'runway' }] });
  });

  test('503 is starting, 404 missing, a network error or 500 offline', async () => {
    const f = fakeFetch({
      'GET http://h/api/headline': { status: 503, body: { detail: 'the treasury is not running' } },
      'GET http://h/api/treasury': { status: 404, body: {} },
      'GET http://h/api/runway': { status: 500, body: {} },
    });
    const api = new Api('http://h/', f.fetch);
    assert.deepStrictEqual(await api.headline(), { state: 'starting' });
    assert.deepStrictEqual(await api.treasury(), { state: 'missing' });
    assert.deepStrictEqual(await api.runway(), { state: 'offline' });
    assert.deepStrictEqual(await api.glossary(), { state: 'offline' });
  });

  test('issueDirective POSTs JSON and returns the stored directive', async () => {
    const stored = { id: 7, type: 'note' };
    const f = fakeFetch({ 'POST http://h/api/directives': { status: 201, body: stored } });
    const api = new Api('http://h/', f.fetch);
    const body = { type: 'note' as const, reason: 'why', params: { text: 'hi' } };
    assert.deepStrictEqual(await api.issueDirective(body), { state: 'ok', data: stored });
    assert.deepStrictEqual(f.calls, [{ url: 'http://h/api/directives', method: 'POST', body }]);
  });

  test('a 422 is invalid, with the server message (a string detail)', async () => {
    const f = fakeFetch({
      'POST http://h/api/directives': { status: 422, body: { detail: 'reserve_months must be positive' } },
    });
    const r = await new Api('http://h/', f.fetch).issueDirective({ type: 'solvency', reason: 'x' });
    assert.deepStrictEqual(r, { state: 'invalid', message: 'reserve_months must be positive' });
  });

  test('a 422 with pydantic errors joins them with their field', async () => {
    const f = fakeFetch({
      'POST http://h/api/directives': {
        status: 422,
        body: {
          detail: [
            { loc: ['body', 'reason'], msg: 'Field required', type: 'missing' },
            { loc: ['body', 'type'], msg: 'Input should be one of …', type: 'enum' },
          ],
        },
      },
    });
    const r = await new Api('http://h/', f.fetch).issueDirective({ type: 'note', reason: '' });
    assert.deepStrictEqual(r, { state: 'invalid', message: 'reason: Field required; type: Input should be one of …' });
  });

  test('a POST that fails otherwise is starting or offline', async () => {
    const f = fakeFetch({ 'POST http://h/api/directives': { status: 503, body: {} } });
    const api = new Api('http://h/', f.fetch);
    assert.deepStrictEqual(await api.issueDirective({ type: 'note', reason: 'x' }), { state: 'starting' });
    assert.deepStrictEqual(await api.revokeDirective(3), { state: 'offline' });
  });

  test('revokeDirective POSTs to the directive and says missing for an unknown id', async () => {
    const f = fakeFetch({
      'POST http://h/api/directives/4/revoke': ok({ id: 4, active: false }),
      'POST http://h/api/directives/9/revoke': { status: 404, body: { detail: 'no directive 9' } },
    });
    const api = new Api('http://h/', f.fetch);
    assert.deepStrictEqual(await api.revokeDirective(4), { state: 'ok', data: { id: 4, active: false } });
    assert.deepStrictEqual(await api.revokeDirective(9), { state: 'missing' });
    assert.strictEqual(f.calls[0].method, 'POST');
  });
});
