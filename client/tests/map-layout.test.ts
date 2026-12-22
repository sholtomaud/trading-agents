import { test, describe } from 'node:test';
import assert from 'node:assert';
import { layoutMap, type LayoutBox, type LayoutLevel } from '../src/services/map-layout.ts';

const OPTS = { width: 1200, nodeWidth: 220, nodeHeight: 120, gapX: 14, gapY: 14, groupGap: 28, headHeight: 30, levelGap: 24 };

const level = (parentId: string | null, n: number, groups: (i: number) => string = () => ''): LayoutLevel => ({
  parentId,
  nodes: Array.from({ length: n }, (_, i) => ({ id: `${parentId ?? 'root'}/${i}`, group: groups(i) })),
});

const overlaps = (a: LayoutBox, b: LayoutBox) =>
  a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

function assertNoOverlap(boxes: LayoutBox[]) {
  for (let i = 0; i < boxes.length; i++) {
    for (let j = i + 1; j < boxes.length; j++) {
      assert.ok(!overlaps(boxes[i], boxes[j]), `${boxes[i].id} overlaps ${boxes[j].id}`);
    }
  }
}

describe('map layout', () => {
  test('five root blobs on one row, centred, in order', () => {
    const l = layoutMap([level(null, 5)], OPTS);
    assert.strictEqual(l.boxes.length, 5);
    const ys = new Set(l.boxes.map((b) => b.y));
    assert.strictEqual(ys.size, 1);
    const xs = l.boxes.map((b) => b.x);
    assert.deepStrictEqual([...xs].sort((a, b) => a - b), xs);
    const left = xs[0];
    const right = OPTS.width - (xs[4] + OPTS.nodeWidth);
    assert.ok(Math.abs(left - right) <= 1, `not centred: ${left} vs ${right}`);
  });

  test('is deterministic', () => {
    const levels = [level(null, 5), level('root/2', 9, (i) => (i < 4 ? 'a' : 'b'))];
    assert.deepStrictEqual(layoutMap(levels, OPTS), layoutMap(levels, OPTS));
  });

  test('each level sits below its parent level, with a heading above it', () => {
    const l = layoutMap([level(null, 5), level('root/1', 3), level('root/1/0', 2)], OPTS);
    const byLevel = (k: number) => l.boxes.filter((b) => b.level === k);
    const bottom = (k: number) => Math.max(...byLevel(k).map((b) => b.y + b.h));
    const top = (k: number) => Math.min(...byLevel(k).map((b) => b.y));
    assert.ok(top(1) >= bottom(0) + OPTS.headHeight);
    assert.ok(top(2) >= bottom(1) + OPTS.headHeight);
    assert.strictEqual(l.heads.length, 3);
    for (const h of l.heads.slice(1)) assert.ok(h.y + OPTS.headHeight <= top(h.level));
    assert.ok(l.height >= bottom(2));
  });

  test('60 nodes on a level wrap without overlap and stay inside the width', () => {
    const l = layoutMap([level(null, 5), level('root/3', 60, (i) => ['red', 'orange', 'green'][i % 3])], OPTS);
    assert.strictEqual(l.boxes.length, 65);
    assertNoOverlap(l.boxes);
    for (const b of l.boxes) assert.ok(b.x >= 0 && b.x + b.w <= OPTS.width, `${b.id} outside: ${b.x}`);
  });

  test('a phone width gives one column, still without overlap', () => {
    const l = layoutMap([level(null, 5), level('root/0', 12)], { ...OPTS, width: 340 });
    assertNoOverlap(l.boxes);
    for (const b of l.boxes) {
      assert.ok(b.x >= 0 && b.x + b.w <= 340);
      assert.ok(b.w <= 340);
    }
  });

  test('groups are kept together, with a wider gap between groups', () => {
    const nodes = level('root/0', 6, (i) => (i < 3 ? 'strategies' : 'traders'));
    const l = layoutMap([level(null, 5), nodes], { ...OPTS, width: 1600 });
    const row = l.boxes.filter((b) => b.level === 1).sort((a, b) => a.x - b.x);
    assert.deepStrictEqual(row.map((b) => b.id), nodes.nodes.map((n) => n.id));
    const gaps = row.slice(1).map((b, i) => b.x - (row[i].x + row[i].w));
    assert.deepStrictEqual(gaps, [OPTS.gapX, OPTS.gapX, OPTS.groupGap, OPTS.gapX, OPTS.gapX]);
  });

  test('an empty level still gets a heading and room for a note', () => {
    const l = layoutMap([level(null, 5), level('root/4', 0)], OPTS);
    assert.strictEqual(l.heads.length, 2);
    assert.ok(l.height > l.heads[1].y + OPTS.headHeight);
  });
});
