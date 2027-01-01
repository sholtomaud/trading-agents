/** Geometry of the simulations' chart: money by day. Pure, so it is tested without a browser. */
import { axisMoney, linearScale, linePath, niceTicks, type Point, type Scale } from './chart-scale.ts';

export interface SimLine {
  key: string;
  label: string;
  /** [day, money], ascending days. */
  points: [number, number][];
}

export interface SimChartModel {
  x: Scale;
  y: Scale;
  plot: { left: number; right: number; top: number; bottom: number };
  yTicks: { y: number; label: string }[];
  xTicks: { x: number; label: string }[];
  lines: { key: string; d: string; end: Point }[];
}

const DAY_STEPS = [1, 5, 10, 30, 60, 90, 180, 365];

export function simChartModel(lines: SimLine[], days: number, width: number, height: number, right: number, include: number[] = []): SimChartModel | null {
  const values = lines.flatMap((l) => l.points.map((p) => p[1])).concat(include);
  if (!values.length) return null;
  const plot = { left: 62, right: width - right, top: 10, bottom: height - 26 };
  const t = niceTicks(Math.min(...values), Math.max(...values), 5);
  const x = linearScale([0, days], [plot.left, plot.right]);
  const y = linearScale([t.lo, t.hi], [plot.bottom, plot.top]);
  const step = DAY_STEPS.find((s) => days / s <= (width < 480 ? 4 : 8)) ?? 365;
  const xTicks = [];
  for (let d = 0; d <= days; d += step) xTicks.push({ x: x(d), label: d === 0 ? 'Start' : `Day ${d}` });
  return {
    x, y, plot, xTicks,
    yTicks: t.ticks.map((v) => ({ y: y(v), label: axisMoney(v) })),
    lines: lines.map((l) => {
      const pts = l.points.map(([d, v]): Point => [x(d), y(v)]);
      return { key: l.key, d: linePath(pts), end: pts.at(-1)! };
    }),
  };
}

/** A closed shape between two edges: along the upper one, back along the lower one. Points are [x, lower y, upper y]. */
export function bandPath(points: [number, number, number][]): string {
  const at = (x: number, y: number) => `${x.toFixed(1)},${y.toFixed(1)}`;
  return `M${points.map(([x, , hi]) => at(x, hi)).join('L')}L${points.slice().reverse().map(([x, lo]) => at(x, lo)).join('L')}Z`;
}

/** Moves labels at `ys` apart so that none is closer than `gap`, keeping their order. */
export function spread(ys: number[], gap: number, top: number, bottom: number): number[] {
  const order = ys.map((_, i) => i).sort((a, b) => ys[a] - ys[b]);
  const out = ys.slice();
  order.forEach((i, k) => {
    out[i] = Math.max(ys[i], k ? out[order[k - 1]] + gap : top);
  });
  const over = out[order.at(-1)!] - bottom;
  if (over > 0) for (const i of order) out[i] -= over;
  return out;
}

/** The value of a line on `day`: its last point at or before it. */
export function valueOn(l: SimLine, day: number): number | null {
  let v: number | null = null;
  for (const [d, x] of l.points) {
    if (d > day) break;
    v = x;
  }
  return v;
}
