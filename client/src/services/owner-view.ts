/** The owner's money questions (GET /api/owner) and the money they put in or take out (POST /api/capital). */
import type { CapitalFlow, OwnerAnswer } from '../../../contract/types.ts';
import { escapeHtml as e, formatEventTime } from './format.ts';

const MINUS = '\u2212';

/** Each question with its answer first, then why, then where to look or change it. */
export function ownerHtml(answers: OwnerAnswer[]): string {
  return `<dl class="owner-list">${answers
    .map(
      (a) => `<div class="owner-row" data-key="${e(a.key)}" data-status="${e(a.status)}"><dt>${e(a.question)}</dt>
        <dd><strong class="owner-answer">${e(a.answer)}</strong>
        <span class="owner-why">${e(a.why)}</span>${
          a.link ? ` <a href="${e(a.link)}">${e(a.link_text ?? 'Details')} →</a>` : ''
        }</dd></div>`
    )
    .join('')}</dl>`;
}

export type FlowAmount = { ok: true; usd: number } | { ok: false; message: string };

/** The amount typed in the form, signed by direction: money in is positive, money out negative. */
export function flowAmount(kind: 'in' | 'out', text: string): FlowAmount {
  const v = Number(text.replace(/[$,\s]/g, ''));
  if (!text.trim() || !Number.isFinite(v) || v <= 0) return { ok: false, message: 'Enter an amount in dollars, more than 0.' };
  return { ok: true, usd: kind === 'in' ? v : -v };
}

const usd = (x: number) => `${x < 0 ? MINUS : '+'}$${Math.abs(x).toLocaleString('en-US', { maximumFractionDigits: 2 })}`;

/** Money already put in or taken out, as the server lists it (newest first). */
export function flowsHtml(flows: CapitalFlow[]): string {
  if (!flows.length) return '<p class="none">No money put in or taken out yet.</p>';
  return `<ul class="flow-list">${flows
    .map(
      (f) => `<li><span class="num ${f.usd < 0 ? 'down' : 'up'}">${e(usd(f.usd))}</span>
        <time datetime="${e(f.ts)}">${e(formatEventTime(f.ts))}</time>${f.note ? `<span class="muted">${e(f.note)}</span>` : ''}</li>`
    )
    .join('')}</ul>`;
}

const day = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric', year: 'numeric' });

/** When the answers are from: the books' last closed day, not the clock, so they change only when the money does. */
export function ownerAt(asOf: string | null | undefined): string {
  if (!asOf) return 'The fund has no closed day yet.';
  return `From the fund's books to the close of ${day.format(new Date(`${asOf}T00:00:00Z`))}, with today's settings and money.`;
}
