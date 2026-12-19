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
