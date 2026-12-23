/** Can the CEO go to sleep (GET /api/overnight)? The verdict, its checks, the worst night, the last 12 hours, and
 * the data for the fund's value and fall-from-peak charts. */
import type { Overnight, OvernightCheck, OvernightRecap, WorstNight } from '../../../contract/types.ts';
import type { LineChartData } from '../components/line-chart/line-chart.ts';
import { escapeHtml as e, formatEventTime } from './format.ts';

const needsLook = (c: OvernightCheck) => c.status === 'warn' || c.status === 'bad';

/** The one sentence, and how many other checks also need a look. */
export function verdictHtml(d: Overnight): string {
  const more = d.checks.filter(needsLook).length - (d.verdict.status === 'ok' ? 0 : 1);
  return `<p class="night-verdict" data-status="${e(d.verdict.status)}" data-testid="verdict">${e(d.verdict.text)}</p>${
    more > 0 ? `<p class="night-more">${more} more thing${more === 1 ? '' : 's'} to check below.</p>` : ''
  }`;
}

export function checksHtml(checks: OvernightCheck[]): string {
  return `<dl class="night-checks">${checks
    .map(
      (c) => `<div class="night-check" data-key="${e(c.key)}" data-status="${e(c.status)}"><dt>${e(c.label)}</dt>
        <dd>${e(c.text)}</dd></div>`
    )
    .join('')}</dl>`;
}

export function worstHtml(w: WorstNight): string {
  return `<p>${e(w.text)}</p><p class="muted">${e(w.response)}</p>`;
}

export function recapHtml(r: OvernightRecap): string {
  const items = r.events
    .map((x) => `<li><time datetime="${e(x.ts)}">${e(formatEventTime(x.ts))}</time> ${e(x.message)}</li>`)
    .join('');
  return `<p>${e(r.text)}</p>${items ? `<ul class="night-events">${items}</ul>` : ''}`;
}

/** Fund value after costs against the same starting money held in BTC. */
export function valueChart(d: Overnight): LineChartData {
  const btc = d.value.filter((p) => p.btc != null).map((p): [string, number] => [p.date, p.btc as number]);
  return {
    label: 'Fund value after costs against the same money held in BTC',
    format: 'money',
    height: 180,
    series: [
      { key: 'btc', label: 'Held in BTC', points: btc, tone: 'muted', dashed: true },
      { key: 'fund', label: 'Fund', points: d.value.map((p): [string, number] => [p.date, p.fund]), tone: 'accent' },
    ],
  };
}

/** How far below its peak the fund is, against the loss limit. */
export function fallChart(d: Overnight): LineChartData {
  const pts = d.drawdown.map((p): [string, number] => [p.date, 0 - p.fall]);
  return {
    label: `Fall from peak against the ${Math.round(d.limit * 100)}% loss limit`,
    format: 'percent',
    height: 180,
    include: [0, 0 - d.limit],
    series: [
      { key: 'limit', label: 'Loss limit', points: pts.map(([t]): [string, number] => [t, 0 - d.limit]), tone: 'down', dashed: true },
      { key: 'fall', label: 'Fall from peak', points: pts, tone: 'warn' },
    ],
  };
}
