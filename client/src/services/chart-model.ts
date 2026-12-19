/**
 * The geometry of a date-by-value chart, as plain data: the plot area, one path per series
 * (optionally filled down to zero), and labelled ticks on both axes. Chart components only
 * turn this into SVG elements.
 */
import { areaPath, bandPath, dateScale, dateTicks, linearScale, linePath, niceTicks, shortDate, type Point } from './chart-scale.ts';

export interface Margin {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

export interface ChartSeries {
  key: string;
  /** `[YYYY-MM-DD, value]`, in date order. */
  points: [string, number][];
}

export interface ChartInput {
  width: number;
  height: number;
  series: ChartSeries[];
  formatY: (v: number) => string;
  margin?: Margin;
  maxYTicks?: number;
  maxXTicks?: number;
  /** Values the y axis must reach, e.g. `[0]` for a drawdown chart. */
  include?: number[];
  /** Fill each series down (or up) to zero. */
  area?: boolean;
  /** Shade between two series, named by key (a forecast's 10th to 90th percentile). */
  band?: { lo: string; hi: string };
}

export interface ChartLine {
  key: string;
  d: string;
  area: string | null;
  /** The last point, for an end marker; null for an empty series. */
  end: { x: number; y: number } | null;
}

export interface ChartModel {
  width: number;
  height: number;
  plot: { left: number; top: number; right: number; bottom: number };
  lines: ChartLine[];
  /** The shaded band's path; null without one. */
  band: string | null;
  yTicks: { value: number; y: number; label: string }[];
  xTicks: { date: string; x: number; label: string }[];
}

export const DEFAULT_MARGIN: Margin = { top: 12, right: 16, bottom: 28, left: 64 };

/** Null when no series has two points (nothing to draw). */
export function chartModel(input: ChartInput): ChartModel | null {
  const { width, height, series, formatY } = input;
  const margin = input.margin ?? DEFAULT_MARGIN;
  if (!series.some((s) => s.points.length >= 2)) return null;

  const all = series.flatMap((s) => s.points);
  const dates = all.map(([d]) => d).sort();
  const first = dates[0];
  const last = dates.at(-1)!;
  const values = all.map(([, v]) => v).concat(input.include ?? []);
  const y = niceTicks(Math.min(...values), Math.max(...values), input.maxYTicks ?? 4);

  const plot = {
    left: margin.left,
    top: margin.top,
    right: width - margin.right,
    bottom: height - margin.bottom,
  };
  const sx = dateScale(first, last, [plot.left, plot.right]);
  const sy = linearScale([y.lo, y.hi], [plot.bottom, plot.top]);
  const zero = Math.min(Math.max(sy(0), plot.top), plot.bottom);

  const project = (points: [string, number][]): Point[] => points.map(([d, v]) => [sx(d), sy(v)]);
  const lines = series.map((s): ChartLine => {
    const pts = project(s.points);
    const end = pts.at(-1);
    return {
      key: s.key,
      d: linePath(pts),
      area: input.area && pts.length >= 2 ? areaPath(pts, zero) : null,
      end: end ? { x: end[0], y: end[1] } : null,
    };
  });

  let band: string | null = null;
  if (input.band) {
    const lo = series.find((s) => s.key === input.band!.lo);
    const hi = series.find((s) => s.key === input.band!.hi);
    if (lo && hi) band = bandPath(project(hi.points), project(lo.points)) || null;
  }

  return {
    width,
    height,
    plot,
    lines,
    band,
    yTicks: y.ticks.map((value) => ({ value, y: sy(value), label: formatY(value) })),
    xTicks: dateTicks(first, last, input.maxXTicks ?? 6).map((date) => ({ date, x: sx(date), label: shortDate(date) })),
  };
}
