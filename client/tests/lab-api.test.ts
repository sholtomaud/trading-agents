import { test, describe } from 'node:test';
import assert from 'node:assert';
import { Api } from '../src/services/api.ts';

describe('Api: the lab', () => {
  test('rooms, a page of agents, one agent and the graduates', async () => {
    const calls: string[] = [];
    const bodies: Record<string, unknown> = {
      'http://h/app/api/lab/rooms': { enabled: true, rooms: [] },
      'http://h/app/api/lab/agents?room=room-1&sort=trials&limit=50&offset=0': { total: 0, agents: [] },
      'http://h/app/api/lab/agents/r1-0001': { id: 'r1-0001' },
      'http://h/app/api/lab/graduates': [],
    };
    const api = new Api('http://h/app/', async (url) => {
      calls.push(url);
      const body = bodies[url];
      return { ok: body !== undefined, status: body === undefined ? 404 : 200, json: async () => body };
    });
    assert.deepStrictEqual(await api.labRooms(), { enabled: true, rooms: [] });
    assert.deepStrictEqual(await api.labAgents('room=room-1&sort=trials&limit=50&offset=0'), { total: 0, agents: [] });
    assert.deepStrictEqual(await api.labAgent('r1-0001'), { id: 'r1-0001' });
    assert.strictEqual(await api.labAgent('nobody'), null);
    assert.deepStrictEqual(await api.labGraduates(), []);
    assert.strictEqual(calls.length, 5);
  });
});
