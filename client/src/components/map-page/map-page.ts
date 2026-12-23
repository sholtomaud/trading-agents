import type { FloorDetail, Headline, RiskLimits } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Api, type Loaded } from '../../services/api.ts';
import { ceoMessage } from '../../services/ceo-view.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { glossaryAttrs } from '../../services/glossary.ts';
import { layoutMap, type LayoutBox, type LayoutLevel } from '../../services/map-layout.ts';
import {
  asOfText,
  buildMap,
  levelTitle,
  nodeStatusLabel,
  pendingNote,
  toggle,
  visibleLevels,
  type MapData,
  type MapNode,
  type PendingState,
} from '../../services/map-model.ts';
import { MIN_DAYS_DEFAULT } from '../../services/pool-view.ts';
import { messageHtml } from '../pool-markup.ts';
import { settingsText } from '../../services/settings-form.ts';
import pool from '../../styles/pool.css?raw';
import ceo from '../../styles/ceo.css?raw';
import template from './map-page.html?raw';
import style from './map-page.css?raw';

const POLL_MS = 30_000;
const SIZE = { nodeWidth: 228, nodeHeight: 148, gapX: 12, gapY: 12, groupGap: 32, headHeight: 30, levelGap: 22, emptyHeight: 36 };

const ok = <T,>(r: Loaded<T>): T | null => (r.state === 'ok' ? r.data : null);

/**
 * The drill-down map ('/map', docs/ceo-plan.md "The drill-down map"): the five headline numbers as
 * nodes that open, with an animated transition, into what drives them, down to floors, clusters of
 * strategies and traders by health, and each strategy and trader. Every node links to its page.
 *
 * The tree (`buildMap`) and the boxes (`layoutMap`) are pure and know nothing of the DOM. This
 * renderer draws them as absolutely positioned HTML moved with CSS transforms, keyed by node id so
 * a refresh updates values in place and the open path survives. Chrome 157 ships HTML-in-Canvas
 * as stable; a canvas renderer could later draw these same live nodes from the same layout.
 */
export class MapPage extends BaseComponent {
  private readonly api = new Api(document.baseURI);
  private timer: ReturnType<typeof setInterval> | null = null;
  private resize: ResizeObserver | null = null;
  private path: string[] = [];
  private data: MapData | null = null;
  private floors: Record<string, FloorDetail> = {};
  private floorState: Record<string, PendingState> = {};
  private items = new Map<string, HTMLLIElement>();
  private boxes = new Map<string, LayoutBox>();
  private width = 0;
  private readonly html = new WeakMap<HTMLElement, string>();

  constructor() {
    super(template, pool + ceo + style);
  }

  init() {
    this.delegate('click', '.node', (ev, el) => {
      const t = ev.target as Element;
      if (t.closest('a, [data-glossary]')) return;
      if (el.dataset.expandable !== 'true') return;
      this.open(Number(el.dataset.level), el.dataset.id!);
    });
    this.delegate('click', '.crumbs button', (_ev, el) => {
      this.path = this.path.slice(0, Number(el.dataset.depth));
      this.render();
    });
  }

  connected() {
    void this.load();
    this.timer = setInterval(() => void this.load(), POLL_MS);
    this.resize = new ResizeObserver(() => {
      const w = this.querySelector<HTMLElement>('.map')!.clientWidth;
      if (w && w !== this.width) this.render();
    });
    this.resize.observe(this.querySelector('.map')!);
  }

  disconnectedCallback() {
    if (this.timer !== null) clearInterval(this.timer);
    this.timer = null;
    this.resize?.disconnect();
    this.resize = null;
  }

  private open(level: number, id: string) {
    this.path = toggle(this.path, level, id);
    this.render();
    this.querySelector<HTMLElement>(`.node[data-id="${CSS.escape(id)}"] .toggle`)?.focus({ preventScroll: true });
  }

  private async load() {
    const [headline, treasury, runway, directives, fund, board, limits] = await Promise.all([
      this.api.headline(),
      this.api.treasury(),
      this.api.runway(),
      this.api.directives(),
      this.api.fund(),
      this.api.strategies(),
      this.api.floor().then(
        (f) => f?.limits ?? null,
        () => null
      ),
    ]);
    // Floors already opened are refreshed too, so their clusters stay current.
    await Promise.all(Object.keys(this.floors).map((id) => this.loadFloor(id, false)));
    const content = this.querySelector<HTMLElement>('.content')!;
    const notice = this.querySelector('.notice')!;
    if (headline.state !== 'ok') {
      this.data = null;
      content.hidden = true;
      notice.innerHTML = messageHtml(ceoMessage(headline.state, 'headline'));
      return;
    }
    notice.innerHTML = '';
    content.hidden = false;
    this.data = this.mapData(headline.data, {
      treasury: ok(treasury),
      runway: ok(runway),
      directives: ok(directives),
      fund: ok(fund),
      minDays: ok(board)?.min_days ?? MIN_DAYS_DEFAULT,
      limits: limits as RiskLimits | null,
    });
    this.querySelector('[data-testid="paper-note"]')!.textContent = headline.data.paper_note;
    this.querySelector('[data-testid="as-of"]')!.textContent = asOfText(headline.data.as_of);
    this.render();
  }

  private mapData(headline: Headline, rest: Omit<MapData, 'headline' | 'floors'>): MapData {
    return { headline, floors: this.floors, ...rest };
  }

  private async loadFloor(id: string, rerender = true) {
    if (!this.floors[id]) this.floorState[id] = 'loading';
    const r = await this.api.floorDetail(id);
    if (r.state === 'ok') {
      this.floors[id] = r.data;
      delete this.floorState[id];
    } else if (!this.floors[id]) {
      this.floorState[id] = r.state;
    }
    if (rerender) this.render();
  }

  private render() {
    if (!this.data) return;
    const root = buildMap({ ...this.data, floors: this.floors });
    const v = visibleLevels(root, this.path);
    this.path = v.path;
    let pendingLabel = '';
    if (v.pending) {
      const id = v.pending.floor;
      pendingLabel = v.levels.at(-1)!.nodes.find((n) => n.id === v.path.at(-1))?.label ?? id;
      if (!this.floorState[id]) void this.loadFloor(id);
    }
    const levels: LayoutLevel[] = v.levels.map((l) => ({ parentId: l.parent?.id ?? null, nodes: l.nodes.map((n) => ({ id: n.id, group: n.group })) }));
    if (v.pending) levels.push({ parentId: v.path.at(-1)!, nodes: [] });

    const map = this.querySelector<HTMLElement>('.map')!;
    this.width = map.clientWidth || 1200;
    const layout = layoutMap(levels, { width: this.width, ...SIZE });
    map.style.height = `${layout.height}px`;
    const prevBoxes = this.boxes;
    this.boxes = new Map(layout.boxes.map((b) => [b.id, b]));

    // Level containers: a heading and a list per level, kept between renders.
    const lists: HTMLUListElement[] = [];
    levels.forEach((lv, k) => {
      let head = map.querySelector<HTMLElement>(`#map-head-${k}`);
      let list = map.querySelector<HTMLUListElement>(`#map-level-${k}`);
      if (!head || !list) {
        head = document.createElement('h2');
        head.className = 'level-head';
        head.id = `map-head-${k}`;
        list = document.createElement('ul');
        list.id = `map-level-${k}`;
        list.setAttribute('aria-labelledby', head.id);
        map.append(head, list);
      }
      const parent = k === 0 ? null : k < v.levels.length ? v.levels[k].parent : { label: pendingLabel };
      head.textContent = levelTitle(parent);
      head.style.transform = `translateY(${layout.heads[k].y}px)`;
      let note = map.querySelector<HTMLElement>(`#map-note-${k}`);
      const empty = !lv.nodes.length;
      if (empty) {
        if (!note) {
          note = document.createElement('p');
          note.className = 'level-note';
          note.id = `map-note-${k}`;
          note.setAttribute('role', 'status');
          map.append(note);
        }
        const pendingFloor = v.pending && k === levels.length - 1 ? v.pending.floor : null;
        note.textContent = pendingFloor
          ? pendingNote(pendingLabel, this.floorState[pendingFloor] ?? 'loading')
          : 'Nothing here: the server lists none.';
        note.style.top = `${layout.heads[k].y + SIZE.headHeight}px`;
      } else note?.remove();
      lists.push(list);
    });
    // Levels that were folded away.
    for (const el of map.querySelectorAll<HTMLElement>('[id^="map-head-"], [id^="map-level-"], [id^="map-note-"]')) {
      if (Number(el.id.split('-').at(-1)) >= levels.length) el.remove();
    }

    const seen = new Set<string>();
    v.levels.forEach((l, k) => {
      for (const n of l.nodes) {
        seen.add(n.id);
        const box = this.boxes.get(n.id)!;
        const open = v.path[k] === n.id;
        let li = this.items.get(n.id);
        const fresh = !li;
        if (!li) {
          li = document.createElement('li');
          this.items.set(n.id, li);
        }
        if (li.parentElement !== lists[k]) lists[k].append(li);
        this.fill(li, n, k, open);
        li.style.width = `${box.w}px`;
        li.style.height = `${box.h}px`;
        const to = `translate(${box.x}px, ${box.y}px)`;
        if (fresh && l.parent) {
          // Grow out of the node that opened it.
          const from = prevBoxes.get(l.parent.id) ?? this.boxes.get(l.parent.id);
          li.classList.add('entering');
          if (from) li.style.transform = `translate(${from.x}px, ${from.y}px)`;
          void li.offsetWidth;
          li.classList.remove('entering');
        }
        li.style.transform = to;
      }
    });
    for (const [id, li] of this.items) {
      if (seen.has(id)) continue;
      this.items.delete(id);
      li.remove();
    }
    this.renderCrumbs(v.levels.slice(1).map((l) => l.parent!), v.path, root);
  }

  private fill(li: HTMLLIElement, n: MapNode, level: number, open: boolean) {
    const expandable = n.children !== null || n.lazy !== null;
    li.className = `node status-${n.status}${open ? ' open' : ''}`;
    li.dataset.id = n.id;
    li.dataset.level = String(level);
    li.dataset.status = n.status;
    li.dataset.expandable = String(expandable);
    if (n.health) li.dataset.health = n.health;
    else delete li.dataset.health;
    const toggleBtn = expandable
      ? `<button type="button" class="toggle" aria-expanded="${open}"${open && n.children !== null ? ` aria-controls="map-level-${level + 1}"` : ''}>${open ? 'Fold' : 'Expand'}<span class="sr"> ${e(n.label)}</span></button>`
      : '<span></span>';
    const html = `<div class="head-row"><span class="label"${n.glossary ? glossaryAttrs(n.glossary) : ''} title="${e(n.label)}">${e(n.label)}</span>
      <span class="status">${e(nodeStatusLabel(n))}</span></div>
      <div class="value" data-testid="value" title="${e(n.value_text)}">${e(n.value_text)}</div>
      <p class="detail" title="${e(settingsText(n.detail))}">${e(settingsText(n.detail))}</p>
      <div class="actions">${toggleBtn}<a href="${e(n.href)}">Open page<span class="sr"> for ${e(n.label)}</span></a></div>`;
    // Only touch the DOM when something changed, so focus and hover survive a refresh.
    if (this.html.get(li) !== html) {
      const focused = li.contains(document.activeElement) ? (document.activeElement as HTMLElement).tagName : null;
      li.innerHTML = html;
      this.html.set(li, html);
      if (focused) li.querySelector<HTMLElement>(focused === 'A' ? 'a' : focused === 'BUTTON' ? '.toggle' : '.label')?.focus({ preventScroll: true });
    }
  }

  private renderCrumbs(parents: MapNode[], path: string[], root: MapNode) {
    const crumbs = [{ label: root.label, depth: 0 }, ...parents.map((p, i) => ({ label: p.label, depth: i + 1 }))];
    const lazyId = path.length > parents.length ? path.at(-1) : null;
    if (lazyId) {
      const last = (parents.at(-1)?.children ?? root.children ?? []).find((n) => n.id === lazyId);
      if (last) crumbs.push({ label: last.label, depth: path.length });
    }
    const current = crumbs.length - 1;
    const html = crumbs
      .map((c, i) => `<li><button type="button" data-depth="${c.depth}"${i === current ? ' aria-current="location"' : ''}>${e(c.label)}</button></li>`)
      .join('');
    const ol = this.querySelector('.crumbs')!;
    if (ol.innerHTML !== html) ol.innerHTML = html;
  }
}

customElements.define('map-page', MapPage);
