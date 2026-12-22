/** Markup shared by the strategy pool pages. */
import { escapeHtml as e } from '../services/format.ts';
import { glossaryAttrs } from '../services/glossary.ts';
import type { Message } from '../services/pool-view.ts';

export interface Tile {
  label: string;
  value: string;
  sub: string;
  tone?: string;
  /** Glossary key: the label shows its definition on hover or focus. */
  glossary?: string;
}

/** Summary tiles as labelled groups; `prefix` keeps their ids unique on the page. */
export function tilesHtml(tiles: Tile[], prefix: string): string {
  return tiles
    .map((t, i) => {
      const id = `${prefix}-${i}`;
      return `<div class="tile" role="group" aria-labelledby="${id}"><span class="label" id="${id}"${glossaryAttrs(t.glossary ?? '')}>${e(t.label)}</span>
        <span class="value ${t.tone ?? ''}">${e(t.value)}</span><span class="sub">${e(t.sub)}</span></div>`;
    })
    .join('');
}

/** The empty state for a page without data: no role, so it never competes with page alerts. */
export function messageHtml(m: Message): string {
  return `<div class="panel empty" data-testid="pool-message"><strong>${e(m.title)}</strong><p>${e(m.text)}</p></div>`;
}

/** The strategies section's views: the leaderboard and the lab's candidates. */
export const STRATEGY_VIEWS: { label: string; href: string }[] = [
  { label: 'Leaderboard', href: '/strategies' },
  { label: 'Lab candidates', href: '/strategies/candidates' },
];

/** A row of sub-tabs as a labelled group (not a second navigation landmark). */
export function subTabsHtml(label: string, tabs: { label: string; href: string }[], current: string): string {
  return `<div class="subtabs" role="group" aria-label="${e(label)}">${tabs
    .map((t) => `<a href="${e(t.href)}"${t.href === current ? ' aria-current="page"' : ''}>${e(t.label)}</a>`)
    .join('')}</div>`;
}

/** "1–100 of 2,345" with previous and next links; nothing when one page holds everything. */
export function pagerHtml(
  p: { from: number; to: number; total: number; prev: number | null; next: number | null },
  href: (offset: number) => string,
  noun: string
): string {
  if (p.prev === null && p.next === null) return '';
  const n = (x: number) => x.toLocaleString('en-US');
  const link = (offset: number | null, text: string, rel: string) =>
    offset === null ? `<span class="off">${e(text)}</span>` : `<a href="${e(href(offset))}" rel="${rel}">${e(text)}</a>`;
  return `<div class="pager" role="group" aria-label="Pages of ${e(noun)}">${link(p.prev, '← Previous', 'prev')}
    <span class="range" data-testid="range">${n(p.from)}–${n(p.to)} of ${n(p.total)} ${e(noun)}</span>${link(p.next, 'Next →', 'next')}</div>`;
}
