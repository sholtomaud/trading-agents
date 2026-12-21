/**
 * Where each node of the drill-down map goes (docs/ceo-plan.md, "The drill-down map"). Pure and
 * deterministic: the same levels and width always give the same boxes. Each open level sits below
 * the one it came from, under a heading, its nodes wrapped into centred rows; nodes of one group
 * (a cluster kind) stay together with a wider gap before the next group. Boxes never overlap.
 *
 * The DOM renderer (map-page) moves absolutely positioned divs to these boxes with CSS transforms.
 * A canvas renderer could read the same boxes: Chrome 157 ships HTML-in-Canvas as stable, which
 * would let the same live HTML nodes be drawn inside a 2D, WebGL or WebGPU canvas later.
 */

export interface LayoutLevel {
  parentId: string | null;
  nodes: { id: string; group: string }[];
}

export interface LayoutOptions {
  width: number;
  nodeWidth: number;
  nodeHeight: number;
  gapX: number;
  gapY: number;
  /** The gap between the last node of one group and the first of the next on a row. */
  groupGap: number;
  /** Room for the heading above each level. */
  headHeight: number;
  /** Space between one level's last row and the next level's heading. */
  levelGap: number;
  /** Room for the "nothing here" note on an empty level. */
  emptyHeight?: number;
}

export interface LayoutBox {
  id: string;
  level: number;
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface LayoutHead {
  level: number;
  y: number;
}

export interface MapLayout {
  boxes: LayoutBox[];
  heads: LayoutHead[];
  height: number;
}

export function layoutMap(levels: LayoutLevel[], o: LayoutOptions): MapLayout {
  const width = Math.max(1, o.width);
  const w = Math.min(o.nodeWidth, width);
  const boxes: LayoutBox[] = [];
  const heads: LayoutHead[] = [];
  let y = 0;
  levels.forEach((lv, level) => {
    heads.push({ level, y });
    y += o.headHeight;
    if (!lv.nodes.length) {
      y += o.emptyHeight ?? 40;
    } else {
      let row: LayoutBox[] = [];
      let x = 0;
      let prevGroup: string | null = null;
      const flush = () => {
        const used = row.length ? row[row.length - 1].x + w : 0;
        const shift = Math.floor((width - used) / 2);
        for (const b of row) b.x += shift;
        boxes.push(...row);
        row = [];
      };
      for (const n of lv.nodes) {
        if (row.length) {
          const gap = n.group !== prevGroup ? o.groupGap : o.gapX;
          x = row[row.length - 1].x + w + gap;
          if (x + w > width) {
            flush();
            y += o.nodeHeight + o.gapY;
            x = 0;
          }
        } else {
          x = 0;
        }
        row.push({ id: n.id, level, x, y, w, h: o.nodeHeight });
        prevGroup = n.group;
      }
      flush();
      y += o.nodeHeight;
    }
    y += o.levelGap;
  });
  return { boxes, heads, height: Math.max(0, y - o.levelGap) };
}
