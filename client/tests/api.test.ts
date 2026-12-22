import { test, describe } from 'node:test';
import assert from 'node:assert';
import { Api } from '../src/services/api.ts';

function fakeFetch(responses: Record<string, { status: number; body: unknown }>) {
  const calls: string[] = [];
  const fetch = async (url: string) => {
    calls.push(url);
    const r = responses[url] ?? { status: 404, body: { detail: 'not found' } };
    return { ok: r.status >= 200 && r.status < 300, status: r.status, json: async () => r.body };
  };
  return { fetch, calls };
}

describe('Api', () => {
  test('paths resolve against the base URL', async () => {
    const f = fakeFetch({
      'http://h/app/api/events?limit=5&before_seq=3': { status: 200, body: [{ seq: 2 }] },
      'http://h/app/api/events?limit=50': { status: 200, body: [] },
      'http://h/app/api/trials/a%2Fb/trades': { status: 200, body: [] },
      'http://h/app/api/candidates': { status: 200, body: [{ id: 'x' }] },
    });
    const api = new Api('http://h/app/', f.fetch);
    assert.deepStrictEqual(await api.events({ limit: 5, beforeSeq: 3 }), [{ seq: 2 }]);
    assert.deepStrictEqual(await api.events({ limit: 50 }), []);
    assert.deepStrictEqual(await api.trades('a/b'), []);
    assert.deepStrictEqual(await api.candidates(), [{ id: 'x' }]);
    assert.strictEqual(f.calls.length, 4);
  });

  test('a missing trial is null; other failures throw', async () => {
    const f = fakeFetch({ 'http://h/api/trials/boom/trades': { status: 500, body: {} } });
    const api = new Api('http://h/', f.fetch);
    assert.strictEqual(await api.trades('nope'), null);
    await assert.rejects(api.trades('boom'), /500/);
  });
});
