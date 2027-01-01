import { test, describe } from 'node:test';
import assert from 'node:assert';
import type { PageContext } from '../../contract/types.ts';
import { PageContextPublisher, contextScriptText } from '../src/services/page-context-publisher.ts';

const setup = () => {
  const written: PageContext[] = [];
  const pub = new PageContextPublisher((c) => written.push(c));
  return { pub, written };
};

describe('PageContextPublisher', () => {
  test('navigating publishes the route base', () => {
    const { pub, written } = setup();
    pub.navigate('/details');
    assert.strictEqual(written.at(-1)!.title, 'Full report');
    assert.strictEqual(pub.current()!.path, '/details');
  });

  test('parts from several slots merge in the order the slots first published', () => {
    const { pub } = setup();
    pub.navigate('/');
    pub.set('/', 'trials', { notes: ['b'] });
    pub.set('/', 'fund', { notes: ['a'] });
    pub.set('/', 'trials', { notes: ['c'] });
    assert.deepStrictEqual(pub.current()!.notes.slice(-2), ['c', 'a']);
  });

  test('a page that publishes before the navigate event keeps its parts', () => {
    const { pub } = setup();
    pub.navigate('/ceo');
    pub.set('/risk', 'risk', { title: 'Risk now' });
    pub.navigate('/risk');
    assert.strictEqual(pub.current()!.title, 'Risk now');
  });

  test('navigating elsewhere drops the old parts; the query does not count as a new page', () => {
    const { pub } = setup();
    pub.navigate('/strategies');
    pub.set('/strategies', 'list', { notes: ['x'] });
    pub.navigate('/strategies?floor=directional');
    assert.ok(pub.current()!.notes.includes('x'));
    pub.navigate('/ceo');
    assert.ok(!pub.current()!.notes.includes('x'));
  });
});

describe('contextScriptText', () => {
  test('JSON that cannot close the script element', () => {
    const t = contextScriptText({ path: '/', title: '</script><b>', purpose: '', as_of: null, numbers: [], entities: [], links: [], notes: [] });
    assert.ok(!t.includes('</'));
    assert.strictEqual(JSON.parse(t).title, '</script><b>');
  });
});
