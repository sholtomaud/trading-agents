/**
 * Path geometry for the trial sparkline, ported from velez-agent's TrialSparkline: equity and
 * benchmark share one axis, with 5% padding top and bottom, and a minimum span so a flat line
 * does not fill the box.
 */

export interface SparklinePaths {
  /** SVG path `d` for the equity line. */
  equity: string;
  /** SVG path `d` for the benchmark, or null with fewer than two points. */
  benchmark: string | null;
  /** y of the starting-capital reference line. */
  baseline: number;
  /** Last equity point at or above the first. */
  up: boolean;
}

const round = (n: number) => Math.round(n * 100) / 100;

export function sparkline(values: number[], benchmark: number[], width: number, height: number): SparklinePaths | null {
  if (values.length < 2) return null;
  const all = benchmark.length >= 2 ? values.concat(benchmark) : values;
  const lo = Math.min(...all);
  const hi = Math.max(...all);
  const span = Math.max(hi - lo, Math.max(Math.abs(hi), 1) * 0.002);
  const y = (v: number) => round(height * (1 - (v - lo) / span) * 0.9 + height * 0.05);
  const path = (vs: number[]) =>
    vs.map((v, i) => `${i ? 'L' : 'M'}${round((width * i) / Math.max(vs.length - 1, 1))},${y(v)}`).join('');
  return {
    equity: path(values),
    benchmark: benchmark.length >= 2 ? path(benchmark) : null,
    baseline: y(values[0]),
    up: values[values.length - 1] >= values[0],
  };
}
