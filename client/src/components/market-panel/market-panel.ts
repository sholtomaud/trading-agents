import { BaseComponent } from '../../core/base-component.ts';
import { markets, marketsStore } from '../../app.ts';
import { escapeHtml as e } from '../../services/format.ts';
import { glossaryAttrs } from '../../services/glossary.ts';
import { freshness, panelInfo, panelView, type PanelId, type PanelRow } from '../../services/markets-view.ts';
import type { MarketsMessage } from '../../../../contract/types.ts';
import { popOut } from './pop-out.ts';
import template from './market-panel.html?raw';
import style from './market-panel.css?raw';

/** The panels on the page: the socket is open while there is at least one. */
let watching = 0;

/**
 * One market panel, live from /ws/markets. Attributes: `panel` (a PanelId), `rows` (show only the first few) and
 * `window` (it fills its own window, so it has no pop-out button). While the socket is down the last numbers
 * stay, faded and marked as not live.
 */
export class MarketPanel extends BaseComponent {
  private readonly onChange = () => this.render();
  private message: MarketsMessage | null = null;
  private last = '';

  constructor() {
    super(template, style);
  }

  private get panel(): PanelId {
    return this.getAttribute('panel') as PanelId;
  }

  private get scope(): string | null {
    try {
      return localStorage.getItem(`market-scope:${this.panel}`);
    } catch {
      return null;
    }
  }

  init() {
    const info = panelInfo(this.panel)!;
    const section = this.querySelector('section')!;
    const title = this.querySelector('h2')!;
    title.textContent = info.title;
    title.title = info.about;
    title.id = `market-${info.id}-title`;
    section.setAttribute('aria-labelledby', title.id);
    const pop = this.querySelector<HTMLButtonElement>('.pop')!;
    pop.hidden = this.hasAttribute('window');
    pop.setAttribute('aria-label', `Open ${info.title} in its own window`);
    pop.addEventListener('click', () => {
      this.querySelector<HTMLElement>('.blocked')!.hidden = popOut([info.id]) === 0;
    });
    const scopes = this.querySelector<HTMLElement>('.scopes')!;
    scopes.hidden = info.scopes.length === 0;
    scopes.setAttribute('aria-label', `${info.title}: market`);
    scopes.innerHTML = info.scopes.map((s) => `<button type="button" data-scope="${s.id}">${e(s.label)}</button>`).join('');
    this.delegate('click', '[data-scope]', (_, b) => {
      try {
        localStorage.setItem(`market-scope:${info.id}`, b.dataset.scope!);
      } catch {
        // Not remembered; the choice still applies below.
      }
      this.show(b.dataset.scope!);
    });
  }

  connected() {
    this.last = '';
    marketsStore.addEventListener('change', this.onChange);
    if (watching++ === 0) {
      marketsStore.setState({ message: null }); // From an earlier page: not live until the socket says so.
      markets.start();
    }
    this.show(this.scope);
  }

  disconnectedCallback() {
    marketsStore.removeEventListener('change', this.onChange);
    if (--watching === 0) markets.stop();
  }

  private chosen: string | null = null;

  private show(scope: string | null) {
    const scopes = panelInfo(this.panel)!.scopes;
    this.chosen = scopes.find((s) => s.id === scope)?.id ?? scopes[0]?.id ?? null;
    for (const b of this.querySelectorAll<HTMLElement>('[data-scope]')) {
      b.setAttribute('aria-pressed', String(b.dataset.scope === this.chosen));
    }
    this.render();
  }

  private render() {
    const { message } = marketsStore.getState();
    if (message) this.message = message;
    const f = freshness(this.message, message !== null);
    const badge = this.querySelector<HTMLElement>('.fresh')!;
    if (badge.textContent !== f.text) badge.textContent = f.text;
    badge.dataset.state = f.state;
    this.toggleAttribute('data-stale', f.state === 'down');
    if (!this.message) return;
    const v = panelView(this.panel, this.message, this.chosen, Number(this.getAttribute('rows')) || undefined);
    const key = JSON.stringify(v);
    if (key === this.last) return;
    this.last = key;
    const none = this.querySelector<HTMLElement>('.none')!;
    none.hidden = v.rows.length > 0;
    none.textContent = v.empty;
    this.querySelector<HTMLElement>('table')!.hidden = v.rows.length === 0;
    this.querySelector('thead')!.innerHTML = `<tr><th scope="col"><span class="sr">Name</span></th>${v.columns.map((c, i) => `<th scope="col" class="r"${glossaryAttrs(v.definitions[i])}>${e(c)}</th>`).join('')}</tr>`;
    let group: string | null = null;
    this.querySelector('tbody')!.innerHTML = v.rows
      .map((r) => {
        const head = r.group !== null && r.group !== group ? `<tr class="group"><th scope="rowgroup" colspan="${v.columns.length + 1}">${e(r.group)}</th></tr>` : '';
        group = r.group;
        return head + rowHtml(r);
      })
      .join('');
  }
}

function rowHtml(r: PanelRow): string {
  const dot = r.live === null ? '' : `<span class="dot${r.live ? ' on' : ''}" title="${r.live ? 'Streaming live' : 'A minute or two behind'}"></span>`;
  const price = r.price === null ? '' : `<span class="num">${e(r.price)}</span>`;
  const sub = [r.detail ? `<span class="what" title="${e(r.detail)}">${e(r.detail)}</span>` : '', price].join('');
  return `<tr data-key="${e(r.key)}"><th scope="row"><span class="name">${e(r.label)}${dot}</span>${sub ? `<span class="sub">${sub}</span>` : ''}</th>${r.cells
    .map((c) => `<td class="r num ${c.tone}">${e(c.text)}</td>`)
    .join('')}</tr>`;
}

customElements.define('market-panel', MarketPanel);
