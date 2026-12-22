/** The fund in plain words (GET /api/fund, `briefing`), and the Sharpe that waits for enough days. */
import type { Briefing } from '../../../contract/types.ts';
import { escapeHtml as e } from './format.ts';
import { sharpe } from './trainees-view.ts';

/** The briefing as HTML: the one-sentence summary, then each line under its title. */
export function briefingHtml(b: Briefing | null | undefined): string {
  if (!b) return '<p class="none">The plain-words summary is not available from this server yet.</p>';
  const lines = b.lines
    .map(
      (l) =>
        `<div data-key="${e(l.key)}"><dt>${e(l.title)}</dt><dd>${e(l.text)}${
          l.link ? ` <a href="${e(l.link)}">Details<span class="sr"> on ${e(l.title.toLowerCase())}</span> →</a>` : ''
        }</dd></div>`
    )
    .join('');
  return `<p class="brief-summary" data-testid="brief-summary">${e(b.summary)}</p>${lines ? `<dl class="brief-lines">${lines}</dl>` : ''}`;
}

export interface SharpeTile {
  value: string;
  sub: string;
  early: boolean;
}

/**
 * A Sharpe for the fund or a floor. Before `judgeDays` forward days it swings on a few days' noise
 * (a nearly flat fund shows −6), so it says too early instead. Without a judging period, the number.
 */
export function sharpeTile(v: number | null, days: number, judgeDays: number | undefined): SharpeTile {
  if (judgeDays !== undefined && days < judgeDays) {
    return { value: 'Too early', sub: `${days} of ${judgeDays} forward days`, early: true };
  }
  return { value: sharpe(v), sub: `annualised, ${days} forward days`, early: false };
}
