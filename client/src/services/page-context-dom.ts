/**
 * The DOM side of the page context: one `<script type="application/json" id="page-context">` in
 * the document head, replaced on every navigation and update. main.ts calls `navigated`; pages call
 * `publishContext` when their data arrives.
 */
import type { PageContext } from '../../../contract/types.ts';
import { Router } from '../core/router/router.ts';
import type { ContextPart } from './page-context.ts';
import { PageContextPublisher, contextScriptText } from './page-context-publisher.ts';

function writeScript(c: PageContext) {
  const script = document.createElement('script');
  script.type = 'application/json';
  script.id = 'page-context';
  script.textContent = contextScriptText(c);
  const old = document.getElementById('page-context');
  if (old) old.replaceWith(script);
  else document.head.append(script);
  document.dispatchEvent(new CustomEvent('page-context', { detail: c }));
}

const publisher = new PageContextPublisher(writeScript);

/** The context of the page shown now. */
export function currentPageContext(): PageContext | null {
  return publisher.current();
}

export function navigated(appPath: string): void {
  publisher.navigate(appPath);
}

/**
 * What `el` shows, under `slot`. Ignored once `el` has left the page, so a slow answer for a page
 * the user navigated away from never lands on the next one.
 */
export function publishContext(el: Element, slot: string, part: ContextPart | ContextPart[]): void {
  if (!el.isConnected) return;
  publisher.set(Router.getInstance().currentPath || '/', slot, part);
}
