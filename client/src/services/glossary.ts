/**
 * The shared glossary (GET /api/glossary): fetched once per page load, then looked up by key for
 * the definition bubbles.
 */
import type { GlossaryEntry } from '../../../contract/types.ts';
import type { Loaded } from './api.ts';
import { escapeHtml } from './format.ts';

export class GlossaryCache {
  private readonly loader: () => Promise<Loaded<GlossaryEntry[]>>;
  private pending: Promise<Map<string, GlossaryEntry> | null> | null = null;
  /** Why the last load gave nothing (`starting`, `missing`, `offline`); null after a good load. */
  unavailable: string | null = null;

  constructor(loader: () => Promise<Loaded<GlossaryEntry[]>>) {
    this.loader = loader;
  }

  private load(): Promise<Map<string, GlossaryEntry> | null> {
    if (!this.pending) {
      this.pending = this.loader().then((r) => {
        if (r.state !== 'ok') {
          this.unavailable = r.state;
          this.pending = null; // try again next time
          return null;
        }
        this.unavailable = null;
        return new Map(r.data.map((e) => [e.key.toLowerCase(), e]));
      });
    }
    return this.pending;
  }

  async lookup(key: string): Promise<GlossaryEntry | null> {
    const index = await this.load();
    return index?.get(key.toLowerCase()) ?? null;
  }
}

export function bubbleLines(e: GlossaryEntry): { term: string; definition: string; extra: string[] } {
  const extra: string[] = [];
  if (e.formula) extra.push(`Formula: ${e.formula}`);
  if (e.unit) extra.push(`Unit: ${e.unit}`);
  return { term: e.term, definition: e.definition, extra };
}

/** Attributes that make an element show its definition on hover or focus (see glossary-tip). */
export function glossaryAttrs(key: string): string {
  return key ? ` data-glossary="${escapeHtml(key)}" tabindex="0"` : '';
}
