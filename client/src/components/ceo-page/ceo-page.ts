import type { Alert, DirectiveState, Fund, Headline } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { ceoPart, unavailablePart } from '../../services/page-context.ts';
import { Api, type Loaded } from '../../services/api.ts';
import {
  activeDirectiveCount,
  ceoMessage,
  floorLine,
  hasCritical,
  indicatorView,
  openAlerts,
  type IndicatorView,
} from '../../services/ceo-view.ts';
import { escapeHtml as e, formatEventTime } from '../../services/format.ts';
import { glossaryAttrs } from '../../services/glossary.ts';
import { rankFloors } from '../../services/pool-view.ts';
import { settingsLinks } from '../../services/settings-form.ts';
import { messageHtml } from '../pool-markup.ts';
import '../owner-answers/owner-answers.ts';
import '../overnight-panel/overnight-panel.ts';
import '../fund-briefing/fund-briefing.ts';
import '../live-fund/live-fund.ts';
import '../market-rail/market-rail.ts';
import pool from '../../styles/pool.css?raw';
import ceo from '../../styles/ceo.css?raw';
import template from './ceo-page.html?raw';
import style from './ceo-page.css?raw';

const POLL_MS = 30_000;
const ALERT_LABELS: Record<string, string> = {
  runway: 'Runway',
  net_cash_flow: 'Net cash flow',
  drawdown: 'Drawdown',
  return_vs_benchmark: 'Return vs benchmark',
  directives: 'Directives',
};

/**
 * The CEO's glance view (GET /api/headline): five indicator tiles, open alerts with a banner for
 * any critical one (Beer's algedonic channel), one line per floor and the directives in force.
 */
export class CeoPage extends BaseComponent {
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
    const [headline, fund, directives] = await Promise.all([this.api.headline(), this.api.fund(), this.api.directives()]);
    const key = JSON.stringify([headline, fund, directives]);
    if (key === this.last) return;
    this.last = key;
    const content = this.querySelector<HTMLElement>('.content')!;
    const notice = this.querySelector('.notice')!;
    if (headline.state !== 'ok') {
      content.hidden = true;
      const m = ceoMessage(headline.state, 'headline');
      notice.innerHTML = messageHtml(m);
      publishContext(this, 'ceo', unavailablePart(m));
      return;
    }
    notice.innerHTML = '';
    content.hidden = false;
    this.renderHeadline(headline.data);
    this.renderFloors(fund);
    this.renderDirectives(directives);
    publishContext(this, 'ceo', ceoPart(headline.data, fund, directives));
  }

  private renderHeadline(h: Headline) {
    const alerts = openAlerts(h.alerts);
    const critical = alerts.filter((a) => a.level === 'critical');
    this.querySelector('.ceo-critical')!.innerHTML = hasCritical(alerts)
      ? `<div class="critical-banner" role="alert"><div><strong>${critical.length === 1 ? 'A critical alert is open' : `${critical.length} critical alerts are open`}</strong>
          <ul>${critical.map((a) => `<li>${e(a.message)}</li>`).join('')}</ul></div></div>`
      : '';
    this.querySelector('.ceo-alerts')!.innerHTML = alerts.length
      ? `<ul class="alert-list" aria-label="Open alerts">${alerts.map(alertHtml).join('')}</ul>`
      : '<p class="none">No open alerts.</p>';

    this.querySelector('.indicators')!.innerHTML = h.indicators.map((i) => indicatorHtml(indicatorView(i))).join('');
    this.querySelector('[data-testid="paper-note"]')!.textContent = h.paper_note;
    this.querySelector('[data-testid="as-of"]')!.textContent = h.as_of
      ? `As of ${h.as_of.slice(0, 10)} ${h.as_of.slice(11, 16)} UTC`
      : 'As of: unknown (no complete day yet)';
  }

  private renderFloors(r: Loaded<Fund>) {
    const box = this.querySelector('.ceo-floors')!;
    if (r.state !== 'ok') {
      box.innerHTML = `<p class="none">Floors unknown: ${r.state === 'offline' ? 'the server could not be reached' : 'the strategy pool is not ready yet'}.</p>`;
      return;
    }
    const lines = rankFloors(r.data.floors).map(floorLine);
    box.innerHTML = lines.length
      ? `<ul class="floor-lines">${lines
          .map(
            (l) => `<li data-floor="${e(l.id)}"><span class="rank">${e(l.rank)}</span><a href="${e(l.href)}">${e(l.name)}</a>
              <span class="num">${e(l.equity)}</span><span class="num ${l.tone}">${e(l.ret)}</span>
              <span class="muted">max drawdown ${e(l.drawdown)} · ${e(l.days)}</span><span class="badge paper">paper</span></li>`
          )
          .join('')}</ul>`
      : '<p class="none">No floors on this server.</p>';
  }

  private renderDirectives(r: Loaded<DirectiveState>) {
    const p = this.querySelector('.ceo-directives')!;
    if (r.state !== 'ok') {
      p.innerHTML = `Directives unknown: ${r.state === 'offline' ? 'the server could not be reached' : 'the treasury is not running yet'}. <a href="/ceo/directives">Directives →</a>`;
      return;
    }
    const c = activeDirectiveCount(r.data);
    const breaches = c.openBreaches ? `<strong class="down">${c.openBreaches} breached now</strong>` : 'none breached';
    p.innerHTML = `<span class="num">${c.active}</span> in force (${c.enforced} enforced), ${breaches}. <a href="/ceo/directives">Review or issue directives →</a>`;
  }
}

function alertHtml(a: Alert): string {
  const status = a.level === 'critical' ? 'critical' : 'warn';
  const ind = a.indicator ? `<span class="muted">${e(ALERT_LABELS[a.indicator] ?? a.indicator)}</span>` : '';
  return `<li class="status-${status}"><span class="level">${status === 'critical' ? 'Critical' : 'Warning'}</span>${ind}
    <span>${e(a.message)}</span><time datetime="${e(a.ts)}">${e(formatEventTime(a.ts))}</time></li>`;
}

function indicatorHtml(v: IndicatorView): string {
  const id = `ind-${v.key}`;
  const arrow = v.trend.arrow ? `<span class="arrow ${v.trend.tone}" role="img" aria-label="${e(v.trend.text)}" title="${e(v.trend.text)}">${v.trend.arrow}</span>` : '';
  return `<div class="ind status-${v.status}" data-key="${e(v.key)}" data-status="${v.status}" role="group" aria-labelledby="${id}">
    <div class="head-row"><span class="label" id="${id}"${glossaryAttrs(v.glossary)}>${e(v.label)}</span>
      <span class="status">${e(v.statusLabel)}</span>${v.paper ? '<span class="badge paper" title="Rests on paper trading income, not real money">paper</span>' : ''}</div>
    <div class="value${v.valueText === 'unknown' ? ' unknown' : ''}" data-testid="value">${e(v.valueText)}${arrow}</div>
    <p class="detail">${settingsLinks(v.detail)}</p>
    <a class="more" href="${e(v.link)}">Drill down<span class="sr"> into ${e(v.label)}</span> →</a>
  </div>`;
}

customElements.define('ceo-page', CeoPage);
