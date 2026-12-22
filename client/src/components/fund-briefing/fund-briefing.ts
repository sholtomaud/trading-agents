import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import { briefingHtml } from '../../services/briefing-view.ts';
import template from './fund-briefing.html?raw';
import style from './fund-briefing.css?raw';

const POLL_MS = 30_000;

/**
 * The fund in plain words, at the top of the CEO page and Home: where the money is, the last
 * decision, why it is quiet, how it is doing and how fresh that is (GET /api/fund, `briefing`).
 * Hidden while the fund is unavailable; the page's own notice says why.
 */
export class FundBriefing extends BaseComponent {
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private last = '';

  constructor() {
    super(template, style);
  }

  connected() {
    this.last = '';
    this.hidden = true;
    void this.load();
    this.timer = setInterval(() => void this.load(), POLL_MS);
  }

  disconnectedCallback() {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
  }

  private async load() {
    const r = await this.api.fund();
    const key = JSON.stringify(r.state === 'ok' ? r.data.briefing : r.state);
    if (key === this.last) return;
    this.last = key;
    this.hidden = r.state !== 'ok';
    if (r.state === 'ok') this.querySelector('.brief-body')!.innerHTML = briefingHtml(r.data.briefing);
  }
}

customElements.define('fund-briefing', FundBriefing);
