import { BaseComponent } from '../../core/base-component.ts';
import { multiple } from '../../services/risk-view.ts';
import template from './exposure-bar.html?raw';
import style from './exposure-bar.css?raw';

/**
 * Open notional as a multiple of equity, on a bar from 0× to at least 2×, with a mark at 1×.
 * Above 1× the trial is leveraged and the bar turns amber.
 */
export class ExposureBar extends BaseComponent {
  #ratio: number | null = null;

  constructor() {
    super(template, style);
  }

  set ratio(ratio: number | null) {
    this.#ratio = ratio;
    if (this.isConnected) this.render();
  }

  connected() {
    this.render();
  }

  private render() {
    const meter = this.querySelector<HTMLElement>('.meter');
    if (!meter) return;
    const ratio = this.#ratio ?? 0;
    const max = Math.max(2, Math.ceil(ratio));
    meter.setAttribute('aria-valuemax', String(max));
    meter.setAttribute('aria-valuenow', ratio.toFixed(2));
    meter.setAttribute('aria-valuetext', multiple(this.#ratio));
    const fill = this.querySelector<HTMLElement>('.fill')!;
    fill.style.width = `${(Math.min(ratio / max, 1) * 100).toFixed(2)}%`;
    fill.classList.toggle('over', ratio > 1.005);
    const one = `${(100 / max).toFixed(2)}%`;
    this.querySelector<HTMLElement>('.mark')!.style.left = one;
    this.querySelector<HTMLElement>('.one')!.style.left = one;
    this.querySelector('.max')!.textContent = `${max}×`;
  }
}

customElements.define('exposure-bar', ExposureBar);
