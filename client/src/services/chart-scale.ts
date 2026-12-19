/**
 * Scales, ticks and path strings for the hand-drawn SVG charts. Pure functions, so every chart's
 * geometry is unit tested without a browser.
 */

export type Scale = (v: number) => number;
export type Point = [x: number, y: number];

/** Maps `domain` linearly onto `range`. An empty domain maps everything to the range's middle. */
export function linearScale([d0, d1]: [number, number], [r0, r1]: [number, number]): Scale {
  const span = d1 - d0;
  if (span === 0) return () => (r0 + r1) / 2;
  return (v) => r0 + ((v - d0) / span) * (r1 - r0);
}

export interface Ticks {
  lo: number;
  hi: number;
  step: number;
  ticks: number[];
}

const decimalsOf = (step: number) => Math.max(0, -Math.floor(Math.log10(step)) + 1);

/**
 * Round tick values covering `[lo, hi]`: the smallest step of 1, 2 or 5 times a power of ten that
 * needs at most `maxIntervals` intervals. The domain is rounded out to whole steps.
 */
export function niceTicks(lo: number, hi: number, maxIntervals = 5): Ticks {
  if (hi < lo) [lo, hi] = [hi, lo];
  if (hi === lo) {
    const pad = Math.max(Math.abs(lo) * 0.01, 1);
    lo -= pad;
    hi += pad;
  }
  const budget = Math.max(1, maxIntervals);
  let power = 10 ** Math.floor(Math.log10((hi - lo) / budget));
  for (;;) {
    for (const m of [1, 2, 5]) {
      const step = m * power;
      const a = Math.floor(lo / step + 1e-9);
      const b = Math.ceil(hi / step - 1e-9);
      if (b - a <= budget) {
        const d = decimalsOf(step);
        const fix = (n: number) => Number(n.toFixed(d)) + 0;
        const ticks: number[] = [];
        for (let i = a; i <= b; i++) ticks.push(fix(i * step));
        return { lo: fix(a * step), hi: fix(b * step), step, ticks };
      }
    }
    power *= 10;
  }
}

const DAY_MS = 86_400_000;

/** Whole UTC days since 1970-01-01 for a `YYYY-MM-DD` date. */
export function dayNumber(date: string): number {
  return Math.round(Date.parse(date + 'T00:00:00Z') / DAY_MS);
}

const fromDayNumber = (n: number) => new Date(n * DAY_MS).toISOString().slice(0, 10);

/** A scale over calendar days from `first` to `last`. */
export function dateScale(first: string, last: string, range: [number, number]): (date: string) => number {
  const s = linearScale([dayNumber(first), dayNumber(last)], range);
  return (date) => s(dayNumber(date));
}

const DAY_STEPS = [1, 2, 7, 14, 28, 56, 91, 182, 364];

/** Dates to label from `first`, every 1, 2, 7, 14 or 28... days: the smallest step within `maxTicks`. */
export function dateTicks(first: string, last: string, maxTicks = 6): string[] {
  const a = dayNumber(first);
  const span = Math.max(dayNumber(last) - a, 0);
  const step = DAY_STEPS.find((s) => Math.floor(span / s) + 1 <= maxTicks) ?? DAY_STEPS.at(-1)!;
  const out: string[] = [];
  for (let d = 0; d <= span; d += step) out.push(fromDayNumber(a + d));
  return out;
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** `Dec 2` for `2026-12-02`. */
export function shortDate(date: string): string {
  const [, m, d] = date.split('-').map(Number);
  return `${MONTHS[m - 1]} ${d}`;
}

const r = (n: number) => Math.round(n * 100) / 100 + 0;

/** SVG path `d` through the points; empty for none. */
export function linePath(points: Point[]): string {
  return points.map(([x, y], i) => `${i ? 'L' : 'M'}${r(x)},${r(y)}`).join('');
}

/** A closed area from the baseline up to the line and back down. */
export function areaPath(points: Point[], baseline: number): string {
  if (!points.length) return '';
  const b = r(baseline);
  return `M${r(points[0][0])},${b}` + linePath(points).replace(/^M/, 'L') + `L${r(points.at(-1)![0])},${b}Z`;
}

const MINUS = '−';

/** A y-axis percentage: `−5%`, `+10%`, `0%`, with only the decimals the value needs. */
export function axisPercent(v: number): string {
  const n = Number((Math.abs(v) * 100).toFixed(4));
  if (n === 0) return '0%';
  return (v < 0 ? MINUS : '+') + String(n) + '%';
}

const dollars = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });

/** A y-axis amount in whole dollars: `$9,500`, `−$50`. */
export function axisMoney(v: number): string {
  const s = '$' + dollars.format(Math.abs(v));
  return v < 0 && s !== '$0' ? MINUS + s : s;
}

/** A y-axis count of months: `12 mo`, `2.5 mo`. */
export function axisMonths(v: number): string {
  return `${Number(v.toFixed(2))} mo`;
}

/** A closed band: along `upper` forward, then back along `lower`. */
export function bandPath(upper: Point[], lower: Point[]): string {
  if (!upper.length || !lower.length) return '';
  return linePath(upper) + linePath(lower.slice().reverse()).replace(/^M/, 'L') + 'Z';
}

/** A y-axis share of 0..1 as an unsigned percent: `25%`, for probabilities. */
export function axisShare(v: number): string {
  return `${Number((v * 100).toFixed(2))}%`;
}
