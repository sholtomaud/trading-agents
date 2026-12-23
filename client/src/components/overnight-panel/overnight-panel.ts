import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import { checksHtml, fallChart, recapHtml, valueChart, verdictHtml, worstHtml } from '../../services/overnight-view.ts';
import { bandSeries } from '../../services/runway-view.ts';
import '../line-chart/line-chart.ts';
import type { LineChart } from '../line-chart/line-chart.ts';
import template from './overnight-panel.html?raw';
import style from './overnight-panel.css?raw';

const POLL_MS = 60_000;

/**
 * Can the CEO go to sleep (GET /api/overnight)? One sentence, three small charts (the fund against holding BTC,
 * its fall from peak against the loss limit, the cash runway forecast), and the checks, the worst plausible night
 * and the last 12 hours a click away. Hidden while the CEO service is unavailable.
 */
export class OvernightPanel extends BaseComponent {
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
    const [r, rw] = await Promise.all([this.api.overnight(), this.api.runway()]);
    const d = r.state === 'ok' ? r.data : null;
    const f = rw.state === 'ok' ? rw.data.latest : null;
    // the clock fields change every poll; the page changes only when something it shows does
    const key = JSON.stringify(d ? [d.verdict, d.checks, d.worst, d.recap.events, d.value, f?.run_at] : r.state);
    if (key === this.last) return;
    this.last = key;
    this.hidden = !d;
    if (!d) return;
    this.querySelector('.night-head')!.innerHTML = verdictHtml(d);
    this.querySelector('.night-checks-body')!.innerHTML = checksHtml(d.checks);
    this.querySelector('.night-worst')!.innerHTML = worstHtml(d.worst);
    this.querySelector('.night-recap')!.innerHTML = recapHtml(d.recap);
    const value = this.querySelector<LineChart>('.night-value')!;
    const fall = this.querySelector<LineChart>('.night-fall')!;
    value.hidden = fall.hidden = d.value.length < 2;
    if (d.value.length >= 2) {
      value.data = valueChart(d);
      fall.data = fallChart(d);
    }
    const runway = this.querySelector<LineChart>('.night-runway')!;
    const b = f ? bandSeries(f) : null;
    const has = !!b && b.p50.length >= 2;
    runway.hidden = !has;
    this.querySelector<HTMLElement>('.night-runway-none')!.hidden = has;
    if (b && has) {
      runway.data = {
        label: 'Fund cash by month after costs and salary: median, with the bad and good cases',
        format: 'money',
        include: [0],
        height: 180,
        band: { lo: 'p10', hi: 'p90', tone: 'accent' },
        series: [
          { key: 'p10', label: 'Bad case', points: b.p10, tone: 'muted', dashed: true },
          { key: 'p90', label: 'Good case', points: b.p90, tone: 'muted', dashed: true },
          { key: 'p50', label: 'Median', points: b.p50, tone: 'accent' },
        ],
      };
    }
  }
}

customElements.define('overnight-panel', OvernightPanel);
