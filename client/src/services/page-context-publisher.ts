/**
 * Holds the current page's context: the route base plus the parts each source of data on the page
 * published, in named slots (a floor has three: the floor, its risk and its traders' calls). DOM-free; the
 * DOM side is page-context-dom.ts.
 */
import type { PageContext } from '../../../contract/types.ts';
import { mergeContext, routeBase, type ContextPart } from './page-context.ts';

const pathOf = (p: string) => p.split('?')[0] || '/';

export class PageContextPublisher {
  private path: string | null = null;
  private readonly slots = new Map<string, ContextPart[]>();
  private latest: PageContext | null = null;

  private readonly write: (c: PageContext) => void;

  constructor(write: (c: PageContext) => void) {
    this.write = write;
  }

  /** A navigation finished: a new page starts from its route base, the same page keeps its parts. */
  navigate(appPath: string): void {
    this.moveTo(pathOf(appPath));
    this.publish();
  }

  /** A source of data on the page at `appPath` published what it shows; replaces its earlier part. */
  set(appPath: string, slot: string, part: ContextPart | ContextPart[]): void {
    this.moveTo(pathOf(appPath));
    this.slots.set(slot, Array.isArray(part) ? part : [part]);
    this.publish();
  }

  current(): PageContext | null {
    return this.latest;
  }

  private moveTo(path: string) {
    if (path === this.path) return;
    this.path = path;
    this.slots.clear();
  }

  private publish() {
    this.latest = mergeContext(routeBase(this.path ?? '/'), [...this.slots.values()].flat());
    this.write(this.latest);
  }
}

/** The context as script text: JSON with `<` escaped, so nothing in it can close the element. */
export function contextScriptText(c: PageContext): string {
  return JSON.stringify(c).replace(/</g, '\\u003c');
}
