import type { PanelId } from '../../services/markets-view.ts';
import { loadBounds, openPanels } from '../../services/market-windows.ts';

interface Screens {
  getScreenDetails?: () => Promise<unknown>;
}

/**
 * Opens a window for each panel (from a click); returns how many the browser blocked. Where a panel was left on
 * another monitor, Chrome and Edge ask once for permission to place windows there; until it is given, and in other
 * browsers, the window opens on this screen and can be dragged.
 */
export function popOut(ids: PanelId[]): number {
  const s = window.screen as Screen & { availLeft?: number; availTop?: number };
  const screen = { left: s.availLeft ?? 0, top: s.availTop ?? 0, width: s.availWidth, height: s.availHeight };
  const elsewhere = ids.some((id) => {
    const b = loadBounds(localStorage, id);
    return b !== null && (b.left + b.width <= screen.left || b.left >= screen.left + screen.width || b.top + b.height <= screen.top || b.top >= screen.top + screen.height);
  });
  const blocked = openPanels(ids, { base: document.baseURI, open: (url, name, f) => window.open(url, name, f), storage: localStorage, screen });
  if (elsewhere) void (window as Screens).getScreenDetails?.().catch(() => undefined);
  return blocked;
}
