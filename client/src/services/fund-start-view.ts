/** Starting the fund again (GET and POST /api/fund/start): its wording, parsing what was typed, and earlier funds. */
import type { EarlierFund, FundStart, FundStartIn } from '../../../contract/types.ts';
import { escapeHtml as e } from './format.ts';
import { glossaryAttrs } from './glossary.ts';

const MINUS = '\u2212';
const day = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric', year: 'numeric' });
export const dayText = (d: string) => day.format(new Date(d.length === 10 ? `${d}T00:00:00Z` : d));
const usd = (x: number) => `$${Math.abs(x).toLocaleString('en-US', { maximumFractionDigits: 0 })}`;
const signed = (x: number) => (Math.abs(x) < 0.5 ? '$0' : `${x < 0 ? MINUS : '+'}${usd(x)}`);

export function startedText(s: FundStart): string {
  const when = s.start ? `started with ${usd(s.total)} on ${dayText(s.start)}` : `starts with ${usd(s.total)}`;
  const set = s.reset_at ? ` You set this on ${dayText(s.reset_at)}.` : '';
  return `This fund ${when}: ${usd(s.directional)} Directional and ${usd(s.market_neutral)} Market-neutral.${set}`;
}

const amount = (text: string) => (text.trim() ? Number(text.replace(/[$,\s]/g, '')) : NaN);

export type StartField = 'directional' | 'market_neutral' | 'start';
export type ReadStart = { ok: true; body: FundStartIn & { start: string } } | { ok: false; errors: Partial<Record<StartField, string>> };

/** The request to send, or what to enter instead. The server checks again. */
export function readStart(raw: Record<StartField, string>, s: FundStart): ReadStart {
  const errors: Partial<Record<StartField, string>> = {};
  const [directional, market_neutral] = (['directional', 'market_neutral'] as const).map((k) => {
    const v = amount(raw[k]);
    if (!(v >= 1 && v <= 1e9)) errors[k] = 'Enter an amount of $1 or more.';
    return v;
  });
  if (!raw.start || !s.earliest || !s.latest || raw.start < s.earliest || raw.start > s.latest) {
    errors.start = s.earliest && s.latest ? `Pick a day from ${dayText(s.earliest)} to ${dayText(s.latest)}.` : 'No day has closed yet.';
  }
  return Object.keys(errors).length ? { ok: false, errors } : { ok: true, body: { directional, market_neutral, start: raw.start } };
}

export function totalText(directional: string, marketNeutral: string): string {
  const total = amount(directional) + amount(marketNeutral);
  return Number.isFinite(total) ? `Total ${usd(total)}` : '';
}

export function confirmText(b: FundStartIn & { start: string }): string {
  return `Start again with ${usd(b.directional + b.market_neutral)} from the close of ${dayText(b.start)}? Every figure changes. This fund is kept under Earlier funds.`;
}

export function earlierHtml(xs: EarlierFund[]): string {
  if (!xs.length) return '';
  const row = (x: EarlierFund) => `<tr><td>${x.start ? e(dayText(x.start)) : ''} to ${x.end ? e(dayText(x.end)) : ''}</td>
    <td class="r num">${usd(x.capital)}${Math.abs(x.owner_money) >= 0.5 ? `<br /><span class="muted">${signed(x.owner_money)} ${x.owner_money > 0 ? 'added' : 'taken out'}</span>` : ''}</td>
    <td class="r num">${x.worth < 0 ? MINUS : ''}${usd(x.worth)}</td><td class="r num ${x.change < -0.5 ? 'down' : x.change > 0.5 ? 'up' : ''}">${signed(x.change)}</td></tr>`;
  return `<h3>Earlier funds</h3><div class="scroll"><table aria-label="Earlier funds"><thead><tr><th scope="col">Days counted</th>
    <th scope="col" class="r">Started with</th><th scope="col" class="r"${glossaryAttrs('nav')}>Worth at the end</th><th scope="col" class="r">Made or lost</th>
    </tr></thead><tbody>${xs.map(row).join('')}</tbody></table></div>`;
}
