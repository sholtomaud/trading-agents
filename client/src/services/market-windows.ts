/**
 * Market panels in their own browser windows: one window per panel, reopened where it was left (this browser's
 * storage). A browser may keep a window on the current screen until the site is allowed to manage windows.
 */
import type { PanelId } from './markets-view.ts';

export interface Bounds {
  left: number;
  top: number;
  width: number;
  height: number;
}

type Store = Pick<Storage, 'getItem' | 'setItem'>;

const key = (id: PanelId) => `market-window:${id}`;
const COLUMNS = 3;

export function saveBounds(storage: Store, id: PanelId, b: Bounds): void {
  try {
    storage.setItem(key(id), JSON.stringify(b));
  } catch {
    // Storage is full or not allowed: the window opens tiled next time.
  }
}

export function loadBounds(storage: Store, id: PanelId): Bounds | null {
  try {
    const b = JSON.parse(storage.getItem(key(id)) || 'null') as Bounds | null;
    if (!b || ![b.left, b.top, b.width, b.height].every((v) => Number.isFinite(v))) return null;
    return b.width >= 200 && b.height >= 150 ? { left: b.left, top: b.top, width: b.width, height: b.height } : null;
  } catch {
    return null;
  }
}

export function features(b: Bounds): string {
  return `popup=yes,left=${b.left},top=${b.top},width=${b.width},height=${b.height}`;
}

/** Where a panel with no saved place goes: `count` windows in rows of three across the screen. */
function tile(at: number, count: number, s: Bounds): Bounds {
  const rows = Math.ceil(count / COLUMNS);
  const width = Math.floor(s.width / COLUMNS);
  const height = Math.floor(s.height / Math.max(rows, 2));
  return { left: s.left + (at % COLUMNS) * width, top: s.top + Math.floor(at / COLUMNS) * height, width, height };
}

export interface OpenOptions {
  /** The app's base URL, with a trailing slash. */
  base: string;
  /** window.open; a null result means the browser blocked it. */
  open: (url: string, name: string, features: string) => unknown;
  storage: Store;
  /** The usable part of the current screen. */
  screen: Bounds;
}

/** Opens (or brings back) a window for each panel; returns how many the browser blocked. */
export function openPanels(ids: PanelId[], o: OpenOptions): number {
  return ids.filter((id, i) => {
    const b = loadBounds(o.storage, id) ?? tile(i, ids.length, o.screen);
    return !o.open(new URL(`markets/${id}`, o.base).href, `market-${id}`, features(b));
  }).length;
}
