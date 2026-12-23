import { test, describe } from 'node:test';
import assert from 'node:assert';
import { features, loadBounds, openPanels, saveBounds, type Bounds } from '../src/services/market-windows.ts';

const memory = () => {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v) };
};
const screen = { left: 0, top: 25, width: 1440, height: 875 };

describe('where windows open', () => {
  test('a window reopens where it was left, also on a monitor to the left', () => {
    const s = memory();
    const b: Bounds = { left: -1900, top: 40, width: 420, height: 600 };
    saveBounds(s, 'gainers', b);
    assert.deepStrictEqual(loadBounds(s, 'gainers'), b);
    assert.strictEqual(features(b), 'popup=yes,left=-1900,top=40,width=420,height=600');
  });

  test('a damaged or silly saved place is ignored', () => {
    for (const bad of ['', '{', 'null', '{"left":1}', '{"left":1,"top":1,"width":5,"height":600}', '{"left":"1","top":1,"width":400,"height":600}']) {
      const s = memory();
      s.setItem('market-window:gainers', bad);
      assert.strictEqual(loadBounds(s, 'gainers'), null, bad);
    }
    const broken = { getItem: () => { throw new Error('denied'); }, setItem: () => { throw new Error('denied'); } };
    assert.strictEqual(loadBounds(broken, 'gainers'), null);
    saveBounds(broken, 'gainers', screen);
  });
});

describe('openPanels', () => {
  const opened: [string, string, string][] = [];
  const open = (url: string, name: string, f: string) => (opened.push([url, name, f]), {});

  test('new windows are tiled on the screen, and each has its own name so it is never opened twice', () => {
    opened.length = 0;
    assert.strictEqual(openPanels(['pulse', 'gainers', 'losers', 'sectors'], { base: 'http://x/app/', open, storage: memory(), screen }), 0);
    assert.deepStrictEqual(opened.map((o) => o.slice(0, 2)), [
      ['http://x/app/markets/pulse', 'market-pulse'], ['http://x/app/markets/gainers', 'market-gainers'],
      ['http://x/app/markets/losers', 'market-losers'], ['http://x/app/markets/sectors', 'market-sectors'],
    ]);
    assert.deepStrictEqual(opened.map((o) => o[2].match(/left=(-?\d+),top=(-?\d+)/)!.slice(1).map(Number)), [[0, 25], [480, 25], [960, 25], [0, 462]]);
  });

  test('counts the windows the browser blocked', () => {
    let n = 0;
    const once = () => (n++ === 0 ? {} : null);
    assert.strictEqual(openPanels(['pulse', 'gainers', 'losers'], { base: 'http://x/', open: once, storage: memory(), screen }), 2);
  });
});
