import { test, describe } from 'node:test';
import assert from 'node:assert';
import { Api, strategiesQuery } from '../src/services/api.ts';

function fakeFetch(responses: Record<string, { status: number; body: unknown }>) {
  const calls: string[] = [];
  const fetch = async (url: string) => {
    calls.push(url);
    const r = responses[url];
    if (!r) throw new TypeError('Failed to fetch');
    return { ok: r.status >= 200 && r.status < 300, status: r.status, json: async () => r.body };
  };
  return { fetch, calls };
}

describe('strategiesQuery', () => {
  test('only the filters that are set', () => {
    assert.strictEqual(strategiesQuery({}), '');
    assert.strictEqual(strategiesQuery({ floor: 'directional' }), '?floor=directional');
    assert.strictEqual(strategiesQuery({ floor: '', status: 'active' }), '?status=active');
    assert.strictEqual(strategiesQuery({ floor: 'market_neutral', status: 'warming_up' }), '?floor=market_neutral&status=warming_up');
  });
});

describe('Api: the strategy pool', () => {
  test('paths resolve against the base URL and the body comes back as ok', async () => {
    const ok = (body: unknown) => ({ status: 200, body });
    const f = fakeFetch({
      'http://h/app/api/fund': ok({ capital: 1 }),
      'http://h/app/api/floors': ok([{ id: 'directional' }]),
      'http://h/app/api/floors/market_neutral': ok({ id: 'market_neutral' }),
      'http://h/app/api/strategies?floor=directional': ok({ strategies: [] }),
      'http://h/app/api/strategies/lab%2F1': ok({ id: 'lab/1' }),
      'http://h/app/api/traders/t1': ok({ id: 't1' }),
      'http://h/app/api/lab/tuning': ok({ settings: [] }),
      'http://h/app/api/ticker': ok({ feed: 'ok', items: [] }),
    });
    const api = new Api('http://h/app/', f.fetch);
    assert.deepStrictEqual(await api.fund(), { state: 'ok', data: { capital: 1 } });
    assert.deepStrictEqual(await api.floors(), { state: 'ok', data: [{ id: 'directional' }] });
    assert.deepStrictEqual(await api.floorDetail('market_neutral'), { state: 'ok', data: { id: 'market_neutral' } });
    assert.deepStrictEqual(await api.strategies({ floor: 'directional' }), { state: 'ok', data: { strategies: [] } });
    assert.deepStrictEqual(await api.strategy('lab/1'), { state: 'ok', data: { id: 'lab/1' } });
    assert.deepStrictEqual(await api.trader('t1'), { state: 'ok', data: { id: 't1' } });
    assert.deepStrictEqual(await api.tuning(), { state: 'ok', data: { settings: [] } });
    assert.deepStrictEqual(await api.ticker(), { state: 'ok', data: { feed: 'ok', items: [] } });
    assert.strictEqual(f.calls.length, 8);
  });

  test('503 means the pool is starting, 404 missing, anything else or no answer offline', async () => {
    const f = fakeFetch({
      'http://h/api/fund': { status: 503, body: { detail: 'starting' } },
      'http://h/api/traders/nope': { status: 404, body: { detail: 'not found' } },
      'http://h/api/strategies/boom': { status: 500, body: {} },
    });
    const api = new Api('http://h/', f.fetch);
    assert.deepStrictEqual(await api.fund(), { state: 'starting' });
    assert.deepStrictEqual(await api.trader('nope'), { state: 'missing' });
    assert.deepStrictEqual(await api.strategy('boom'), { state: 'offline' });
    assert.deepStrictEqual(await api.ticker(), { state: 'offline' });
  });
});
