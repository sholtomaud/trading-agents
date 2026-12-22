import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import { GlossaryCache, bubbleLines } from '../../services/glossary.ts';
import { LABEL_SELECTOR, annotate } from '../../services/glossary-labels.ts';
import template from './glossary-tip.html?raw';
import style from './glossary-tip.css?raw';

/** One glossary per page load, shared by every definition bubble. */
export const glossary = new GlossaryCache(() => new Api(document.baseURI).glossary());

const GAP = 8;

/**
 * The definition bubble. One instance sits in the body (main.ts adds it); any element with
 * `data-glossary="<key>"` (see `glossaryAttrs`) shows its glossary entry on hover or focus. Column
 * headers, tile labels and fact labels without a key get one from the label map
 * (glossary-labels.ts) as pages render, so every indicator explains itself.
 */
export class GlossaryTip extends BaseComponent {
  private current: HTMLElement | null = null;
  private readonly onOver = (e: Event) => {
    const el = (e.target as Element | null)?.closest?.<HTMLElement>('[data-glossary]');
    if (el && el !== this.current) void this.show(el);
  };
  private readonly onOut = (e: Event) => {
    const el = (e.target as Element | null)?.closest?.<HTMLElement>('[data-glossary]');
    const to = (e as MouseEvent | FocusEvent).relatedTarget as Node | null;
    if (el && el === this.current && !(to && el.contains(to))) this.hide();
  };
  private readonly onKey = (e: KeyboardEvent) => {
    if (e.key === 'Escape') this.hide();
  };
  /** A focused label keeps its bubble when the page scrolls (focusing it may scroll it into view);
   * a hovered one loses it, since the pointer is no longer over it. */
  private readonly onScroll = () => {
    const el = this.current;
    const bubble = this.querySelector<HTMLElement>('.bubble');
    if (el && el === document.activeElement) {
      if (bubble && !bubble.hidden) this.place(el, bubble);
    } else this.hide();
  };
  private observer: MutationObserver | null = null;
  private pending = false;
  private readonly onMutate = () => {
    if (this.pending) return;
    this.pending = true;
    queueMicrotask(() => {
      this.pending = false;
      annotate(document.querySelectorAll<HTMLElement>(LABEL_SELECTOR));
    });
  };

  constructor() {
    super(template, style);
  }

  connected() {
    document.addEventListener('mouseover', this.onOver);
    document.addEventListener('focusin', this.onOver);
    document.addEventListener('mouseout', this.onOut);
    document.addEventListener('focusout', this.onOut);
    document.addEventListener('keydown', this.onKey);
    window.addEventListener('scroll', this.onScroll, { passive: true });
    this.observer = new MutationObserver(this.onMutate);
    this.observer.observe(document.body, { childList: true, subtree: true });
    this.onMutate();
  }

  disconnectedCallback() {
    document.removeEventListener('mouseover', this.onOver);
    document.removeEventListener('focusin', this.onOver);
    document.removeEventListener('mouseout', this.onOut);
    document.removeEventListener('focusout', this.onOut);
    document.removeEventListener('keydown', this.onKey);
    window.removeEventListener('scroll', this.onScroll);
    this.observer?.disconnect();
    this.observer = null;
  }

  private async show(el: HTMLElement) {
    this.current = el;
    const key = el.dataset.glossary!;
    const entry = await glossary.lookup(key);
    if (this.current !== el || !el.isConnected) return;
    const bubble = this.querySelector<HTMLElement>('.bubble')!;
    if (entry) {
      const b = bubbleLines(entry);
      this.querySelector('.term')!.textContent = b.term;
      this.querySelector('.definition')!.textContent = b.definition;
      this.querySelector('.extra')!.textContent = b.extra.join('\n');
    } else {
      this.querySelector('.term')!.textContent = el.textContent?.trim() || key;
      this.querySelector('.definition')!.textContent = glossary.unavailable
        ? 'Definition unavailable: the glossary could not be loaded from the server.'
        : 'No definition in the glossary yet.';
      this.querySelector('.extra')!.textContent = '';
    }
    el.setAttribute('aria-describedby', bubble.id);
    bubble.hidden = false;
    this.place(el, bubble);
  }

  private place(el: HTMLElement, bubble: HTMLElement) {
    const r = el.getBoundingClientRect();
    const w = bubble.offsetWidth;
    const h = bubble.offsetHeight;
    const left = Math.max(GAP, Math.min(r.left, window.innerWidth - w - GAP));
    const below = r.bottom + GAP;
    const top = below + h > window.innerHeight - GAP && r.top - GAP - h > GAP ? r.top - GAP - h : below;
    bubble.style.left = `${Math.round(left)}px`;
    bubble.style.top = `${Math.round(top)}px`;
  }

  private hide() {
    this.current?.removeAttribute('aria-describedby');
    this.current = null;
    const bubble = this.querySelector<HTMLElement>('.bubble');
    if (bubble) bubble.hidden = true;
  }
}

customElements.define('glossary-tip', GlossaryTip);
