import { BaseComponent } from '../../core/base-component.ts';
import { escapeHtml as e, money } from '../../services/format.ts';
import { bandPath, simChartModel, spread, valueOn, type SimChartModel, type SimLine } from '../../services/sim-chart-model.ts';
import template from './sim-chart.html?raw';
import style from './sim-chart.css?raw';

export interface SimChartLine extends SimLine {
  /** main: the line the chart is about; second: what it is compared with; each: one of many. */
  role: 'main' | 'second' | 'each';
  /** Written at the line's end. */
  end?: string;
}

export interface SimChartData {
  label: string;
  days: number;
  lines: SimChartLine[];
  /** A dashed line across, e.g. where the fund closes. */
  level?: { value: number; label: string };
  legend?: boolean;
  /** [day, low, high]: a shaded range behind the lines. */
  band?: [number, number, number][];
  height?: number;
}

const FALLBACK_WIDTH = 640;
const END_LABEL = 62;

/**
 * Simulated money by day. `playhead` shows the lines only up to that day, so a replay never gives away what comes
 * next; moving it only moves a clip and a marker, so it can follow a fast replay. Hover (or the arrow keys) reads a
 * day: every line of a replay, or the nearest of many runs.
 */
export class SimChart extends BaseComponent {
  #data: SimChartData | null = null;
  #model: SimChartModel | null = null;
  #playhead: number | null = null;
  #width = 0;
  #observer: ResizeObserver | null = null;
  #clip = `sim-clip-${Math.random().toString(36).slice(2)}`;

  constructor() {
    super(template, style);
  }

  set data(data: SimChartData) {
    this.#data = data;
    if (this.isConnected) this.draw();
  }

  set playhead(day: number | null) {
    this.#playhead = day;
    this.move();
  }

  init() {
    const plot = this.querySelector<HTMLElement>('.plot')!;
    plot.addEventListener('pointermove', (ev) => this.hover(ev));
    plot.addEventListener('pointerleave', () => this.leave());
  }

  connected() {
    this.#observer = new ResizeObserver(() => {
      const w = Math.round(this.clientWidth);
      if (w && w !== this.#width) this.draw();
    });
    this.#observer.observe(this);
    this.draw();
  }

  disconnectedCallback() {
    this.#observer?.disconnect();
    this.#observer = null;
  }

  private draw() {
    const d = this.#data;
    const svg = this.querySelector('svg');
    if (!d || !svg) return;
    const width = (this.#width = Math.round(this.clientWidth) || FALLBACK_WIDTH);
    const height = d.height ?? 260;
    const named = d.lines.filter((l) => l.end);
    const m = (this.#model = simChartModel(d.lines, d.days, width, height, named.length ? END_LABEL : 14, [...(d.level ? [d.level.value] : []), ...(d.band ?? []).flatMap((b) => [b[1], b[2]])]));
    svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
    svg.setAttribute('height', String(height));
    svg.setAttribute('aria-label', d.label);
    this.querySelector('.legend')!.innerHTML = d.legend === false ? '' : d.lines
      .map((l) => `<span class="key"><span class="swatch ${l.role}"></span>${e(l.label)}</span>`).join('');
    if (!m) {
      svg.innerHTML = '';
      return;
    }
    const { left, right, top, bottom } = m.plot;
    const grid = m.yTicks.map((t) => `<line x1="${left}" x2="${right}" y1="${t.y}" y2="${t.y}"/><text x="${left - 8}" y="${t.y}" text-anchor="end" dominant-baseline="middle">${e(t.label)}</text>`).join('');
    const days = m.xTicks.map((t, i) => `<text x="${t.x}" y="${bottom + 18}" text-anchor="${i === 0 ? 'start' : t.x > right - 20 ? 'end' : 'middle'}">${e(t.label)}</text>`).join('');
    const level = d.level ? `<line class="level" x1="${left}" x2="${right}" y1="${m.y(d.level.value)}" y2="${m.y(d.level.value)}"/><text x="${left + 6}" y="${m.y(d.level.value) - 6}">${e(d.level.label)}</text>` : '';
    const band = d.band?.length ? `<path class="band" d="${bandPath(d.band.map(([x, lo, hi]) => [m.x(x), m.y(lo), m.y(hi)]))}"/>` : '';
    const paths = d.lines.map((l, i) => `<path class="line ${l.role}" data-key="${e(l.key)}" d="${m.lines[i].d}"/>`).join('');
    const ends = d.lines.flatMap((l, i) => (l.end ? [{ l, at: m.lines[i].end }] : []));
    const ys = ends.length ? spread(ends.map((x) => x.at[1]), 14, top + 6, bottom) : [];
    const labels = ends.map((x, i) => `<circle class="dot ${x.l.role}" cx="${x.at[0]}" cy="${x.at[1]}" r="4"/><text x="${x.at[0] + 9}" y="${ys[i]}" dominant-baseline="middle">${e(x.l.end!)}</text>`).join('');
    svg.innerHTML = `<defs><clipPath id="${this.#clip}"><rect x="0" y="0" width="${width}" height="${height}"/></clipPath></defs>
      <g class="grid">${grid}</g>${days}${level}<g clip-path="url(#${this.#clip})">${band}${paths}</g>${labels}
      <line class="now" y1="${top}" y2="${bottom}" hidden/><circle class="dot main head" r="4.5" hidden/><line class="cross" y1="${top}" y2="${bottom}" hidden/>`;
    this.move();
  }

  private move() {
    const m = this.#model;
    const rect = this.querySelector('clipPath rect');
    if (!m || !rect || this.#playhead === null) return;
    const x = m.x(this.#playhead);
    rect.setAttribute('width', String(x));
    const now = this.querySelector('.now')!;
    now.removeAttribute('hidden');
    now.setAttribute('x1', String(x));
    now.setAttribute('x2', String(x));
    const main = this.#data!.lines.find((l) => l.role === 'main');
    const v = main && valueOn(main, this.#playhead);
    if (v === null || v === undefined) return;
    const head = this.querySelector('.head')!;
    head.removeAttribute('hidden');
    head.setAttribute('cx', String(x));
    head.setAttribute('cy', String(m.y(v)));
  }

  private hover(ev: PointerEvent) {
    const m = this.#model;
    const d = this.#data;
    if (!m || !d) return;
    const box = this.querySelector('svg')!.getBoundingClientRect();
    const px = ev.clientX - box.left;
    const py = ev.clientY - box.top;
    const last = Math.floor(this.#playhead ?? d.days);
    const day = Math.round(((px - m.plot.left) / (m.plot.right - m.plot.left)) * d.days);
    if (day < 0 || day > last) return this.leave();
    let shown = d.lines.map((l) => ({ l, v: valueOn(l, day) })).filter((x): x is { l: SimChartLine; v: number } => x.v !== null);
    if (d.lines.some((l) => l.role === 'each')) {
      shown = shown.sort((a, b) => Math.abs(m.y(a.v) - py) - Math.abs(m.y(b.v) - py)).slice(0, 1);
    }
    for (const p of this.querySelectorAll('.line')) p.classList.toggle('hot', shown.length === 1 && d.lines.length > 1 && p.getAttribute('data-key') === shown[0].l.key);
    const cross = this.querySelector('.cross')!;
    cross.removeAttribute('hidden');
    cross.setAttribute('x1', String(m.x(day)));
    cross.setAttribute('x2', String(m.x(day)));
    const tip = this.querySelector<HTMLElement>('.tip')!;
    tip.innerHTML = `<span>${day === 0 ? 'Start' : `Day ${day}`}</span>${shown.map((x) => `<span>${e(x.l.label)} <strong>${e(money(x.v))}</strong></span>`).join('')}`;
    tip.hidden = false;
    const w = tip.offsetWidth;
    tip.style.left = `${Math.max(0, m.x(day) + 12 + w > box.width ? m.x(day) - 12 - w : m.x(day) + 12)}px`;
  }

  private leave() {
    this.querySelector<HTMLElement>('.tip')!.hidden = true;
    this.querySelector('.cross')?.setAttribute('hidden', '');
    for (const p of this.querySelectorAll('.hot')) p.classList.remove('hot');
  }
}

customElements.define('sim-chart', SimChart);
