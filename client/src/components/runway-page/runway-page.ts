import type { RunwayHistory } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { runwayPart, unavailablePart } from '../../services/page-context.ts';
import { Api } from '../../services/api.ts';
import { ceoMessage } from '../../services/ceo-view.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { glossaryAttrs } from '../../services/glossary.ts';
import { bandSeries, historySeries, runwaySummary } from '../../services/runway-view.ts';
import '../line-chart/line-chart.ts';
import type { LineChart } from '../line-chart/line-chart.ts';
import { messageHtml } from '../pool-markup.ts';
import { runwayTiles } from '../../services/page-views.ts';
import pool from '../../styles/pool.css?raw';
import ceo from '../../styles/ceo.css?raw';
import template from './runway-page.html?raw';
import style from './runway-page.css?raw';

const POLL_MS = 60_000;

/** The runway forecast (GET /api/runway): the latest run, its capital band and how runs moved. */
export class RunwayPage extends BaseComponent {
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private last = '';

  constructor() {
    super(template, pool + ceo + style);
  }

  connected() {
    this.last = '';
    void this.load();
    this.timer = setInterval(() => void this.load(), POLL_MS);
  }

  disconnectedCallback() {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
  }

  private async load() {
    const r = await this.api.runway();
    const key = JSON.stringify(r);
    if (key === this.last) return;
    this.last = key;
    const content = this.querySelector<HTMLElement>('.content')!;
    const notice = this.querySelector('.notice')!;
    if (r.state !== 'ok') {
      content.hidden = true;
      const m = ceoMessage(r.state, 'runway forecast');
      notice.innerHTML = messageHtml(m);
      publishContext(this, 'runway', unavailablePart(m));
      return;
    }
    notice.innerHTML = '';
    content.hidden = false;
    this.render(r.data);
    publishContext(this, 'runway', runwayPart(r.data));
  }

  private render(h: RunwayHistory) {
    const f = h.latest;
    const none = this.querySelector<HTMLElement>('.rw-none')!;
    const latest = this.querySelector<HTMLElement>('.rw-latest')!;
    none.hidden = f !== null;
    latest.hidden = f === null;
    if (f === null) {
      none.innerHTML = messageHtml({
        title: 'Runway unknown: no forecast has run yet',
        text: 'The forecast runs nightly after the daily marks. This page fills in after the first run.',
      });
    } else {
      const s = runwaySummary(f);
      const tile = (label: string, value: string, sub: string, key: string, i: number) =>
        `<div class="tile" role="group" aria-labelledby="rw-${i}"><div class="head-row"><span class="label" id="rw-${i}"${glossaryAttrs(key)}>${e(label)}</span><span class="badge paper">paper</span></div>
          <span class="value">${e(value)}</span><span class="sub">${e(sub)}</span></div>`;
      this.querySelector('.rw-tiles')!.innerHTML = runwayTiles(f).map((x, i) => tile(x.label, x.value, x.sub, x.glossary ?? '', i)).join('');
      this.querySelector('[data-testid="note"]')!.textContent = s.note;
      this.querySelector('.rw-facts')!.innerHTML = [
        ['Prior', s.prior],
        ['Evidence', s.evidence],
        ['Horizon', `${f.horizon_months} months`],
        ['Run at', s.runAt],
        ['Seed', String(f.seed)],
      ]
        .map(([k, v]) => `<dt>${e(k)}</dt><dd>${e(v)}</dd>`)
        .join('');

      const b = bandSeries(f);
      const chart = this.querySelector<LineChart>('.rw-band')!;
      const has = b.p50.length >= 2;
      chart.hidden = !has;
      this.querySelector<HTMLElement>('.rw-band-none')!.hidden = has;
      if (has) {
        chart.data = {
          label: 'Fund capital by month: median with the 10th to 90th percentile band (paper)',
          format: 'money',
          include: [0],
          height: 260,
          band: { lo: 'p10', hi: 'p90', tone: 'accent' },
          series: [
            { key: 'p10', label: '10th percentile', points: b.p10, tone: 'muted', dashed: true },
            { key: 'p90', label: '90th percentile', points: b.p90, tone: 'muted', dashed: true },
            { key: 'p50', label: 'Median', points: b.p50, tone: 'accent' },
          ],
        };
      }
    }

    const hs = historySeries(f, h.history);
    const enough = hs.median.length >= 2;
    this.querySelector<HTMLElement>('.rw-history')!.hidden = !enough;
    this.querySelector<HTMLElement>('.rw-history-none')!.hidden = enough;
    if (enough) {
      this.querySelector('.rw-history-lead')!.textContent =
        'The median runway and the chance of closing within 12 months, one point per nightly run.' +
        (hs.capped ? ' A median beyond the horizon is drawn at the horizon.' : '');
      this.querySelector<LineChart>('.rw-median')!.data = {
        label: 'Median runway by nightly run',
        format: 'months',
        include: [0],
        height: 180,
        series: [{ key: 'median', label: 'Median runway (months)', points: hs.median, tone: 'accent' }],
      };
      this.querySelector<LineChart>('.rw-pclose')!.data = {
        label: 'Chance of closing within 12 months by nightly run',
        format: 'share',
        include: [0],
        height: 180,
        series: [{ key: 'pclose', label: 'P(close within 12 months)', points: hs.pClose, tone: 'down' }],
      };
    }
  }
}

customElements.define('runway-page', RunwayPage);
