import { BaseComponent } from '../../core/base-component.ts';
import { sparkline } from '../../services/sparkline.ts';
import template from './trial-sparkline.html?raw';
import style from './trial-sparkline.css?raw';

const W = 300;
const H = 64;

export interface SparklineData {
  equity: number[];
  benchmark: number[];
  /** Accessible description, e.g. "Equity against BTC buy-and-hold". */
  label: string;
}

/** Equity (solid, green or red) and benchmark (dashed) on one axis, with a start-capital line. */
export class TrialSparkline extends BaseComponent {
  #data: SparklineData | null = null;

  constructor() {
    super(template, style);
  }

  set data(data: SparklineData) {
    this.#data = data;
    if (this.isConnected) this.render();
  }

  connected() {
    this.render();
  }

  private render() {
    const svg = this.querySelector('svg');
    if (!svg || !this.#data) return;
    const p = sparkline(this.#data.equity, this.#data.benchmark, W, H);
    svg.setAttribute('aria-label', this.#data.label);
    svg.innerHTML = p
      ? `<line class="baseline" x1="0" x2="${W}" y1="${p.baseline}" y2="${p.baseline}" vector-effect="non-scaling-stroke"/>` +
        (p.benchmark ? `<path class="benchmark" d="${p.benchmark}"/>` : '') +
        `<path class="equity ${p.up ? 'up' : 'down'}" d="${p.equity}"/>`
      : '';
  }
}

customElements.define('trial-sparkline', TrialSparkline);
