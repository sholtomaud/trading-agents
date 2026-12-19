import { BaseComponent } from '../../core/base-component.ts';
import { chartModel } from '../../services/chart-model.ts';
import { axisMoney, axisMonths, axisPercent, axisShare } from '../../services/chart-scale.ts';
import { escapeHtml as e } from '../../services/format.ts';
import template from './line-chart.html?raw';
import style from './line-chart.css?raw';

export type Tone = 'up' | 'down' | 'accent' | 'muted' | 'warn';

export interface LineSeries {
  /** Also the path's class, e.g. `equity`. */
  key: string;
  /** Legend text. */
  label: string;
  points: [string, number][];
  tone: Tone;
  dashed?: boolean;
}

export interface LineChartData {
  /** Accessible name of the chart. */
  label: string;
  series: LineSeries[];
  /** `share`: a 0..1 probability, unsigned. */
  format: 'money' | 'percent' | 'months' | 'share';
  /** Shade between two series by key, e.g. a forecast's 10th to 90th percentile. */
  band?: { lo: string; hi: string; tone: Tone };
  /** Fill each series to zero (a drawdown chart). */
  area?: boolean;
  /** Values the y axis must reach. */
  include?: number[];
  height?: number;
  /** Show the legend (default true). It lists the series top-most first, the reverse of draw order. */
  legend?: boolean;
}

const FALLBACK_WIDTH = 640;

/** A date-by-value chart in SVG: y grid and labels, date ticks, one line (or area) per series. */
export class LineChart extends BaseComponent {
  #data: LineChartData | null = null;
  #width = 0;
  #observer: ResizeObserver | null = null;

  constructor() {
    super(template, style);
  }

  set data(data: LineChartData) {
    this.#data = data;
    if (this.isConnected) this.render();
  }

  connected() {
    this.#observer = new ResizeObserver(() => {
      const w = Math.round(this.clientWidth);
      if (w && w !== this.#width) this.render();
    });
    this.#observer.observe(this);
    this.render();
  }

  disconnectedCallback() {
    this.#observer?.disconnect();
    this.#observer = null;
  }

  private render() {
    const svg = this.querySelector('svg');
    const d = this.#data;
    if (!svg || !d) return;
    const width = (this.#width = Math.round(this.clientWidth) || FALLBACK_WIDTH);
    const height = d.height ?? 260;
    const narrow = width < 480;
    const m = chartModel({
      width,
      height,
      series: d.series.map((s) => ({ key: s.key, points: s.points })),
      formatY: { money: axisMoney, percent: axisPercent, months: axisMonths, share: axisShare }[d.format],
      band: d.band ? { lo: d.band.lo, hi: d.band.hi } : undefined,
      include: d.include,
      area: d.area,
      maxYTicks: height < 200 ? 3 : 4,
      maxXTicks: narrow ? 4 : 8,
      margin: { top: 10, right: 12, bottom: 26, left: d.format === 'money' ? 62 : 48 },
    });
    const range = d.series[0]?.points.length
      ? `, ${d.series[0].points[0][0]} to ${d.series[0].points.at(-1)![0]}`
      : '';
    svg.setAttribute('aria-label', d.label + range);
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    svg.setAttribute('height', String(height));

    this.querySelector('.legend')!.innerHTML =
      d.legend === false
        ? ''
        : d.series
            .slice()
            .reverse()
            .map(
              (s) =>
                `<span class="key tone-${s.tone}"><span class="swatch${s.dashed ? ' dashed' : ''}"></span><span>${e(s.label)}</span></span>`
            )
            .join('');

    if (!m) {
      svg.innerHTML = '';
      return;
    }
    const { plot } = m;
    const grid = m.yTicks
      .map(
        (t) =>
          `<line class="${t.value === 0 ? 'zero' : ''}" x1="${plot.left}" x2="${plot.right}" y1="${t.y}" y2="${t.y}"/>` +
          `<text class="y-tick" x="${plot.left - 8}" y="${t.y}" text-anchor="end" dominant-baseline="middle">${e(t.label)}</text>`
      )
      .join('');
    const xTicks = m.xTicks
      .map((t, i) => {
        const anchor = i === 0 && t.x - plot.left < 20 ? 'start' : t.x > plot.right - 20 ? 'end' : 'middle';
        return `<text class="x-tick" x="${t.x}" y="${plot.bottom + 18}" text-anchor="${anchor}">${e(t.label)}</text>`;
      })
      .join('');
    const lines = m.lines
      .map((l, i) => {
        const s = d.series[i];
        const cls = `tone-${s.tone}`;
        return (
          (l.area ? `<path class="area ${e(s.key)} ${cls}" d="${l.area}"/>` : '') +
          `<path class="line ${e(s.key)} ${cls}${s.dashed ? ' dashed' : ''}" d="${l.d}"/>` +
          (l.end && !s.dashed ? `<circle class="end ${cls}" cx="${l.end.x}" cy="${l.end.y}" r="3.5"/>` : '')
        );
      })
      .join('');
    const band = m.band && d.band ? `<path class="band tone-${d.band.tone}" d="${m.band}"/>` : '';
    svg.innerHTML = `<g class="grid">${grid}</g><g>${xTicks}</g>${band}${lines}`;
  }
}

customElements.define('line-chart', LineChart);
