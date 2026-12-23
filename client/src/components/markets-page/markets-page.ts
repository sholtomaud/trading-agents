import { BaseComponent } from '../../core/base-component.ts';
import { marketsStore } from '../../app.ts';
import { PANELS, PRICED_BY, panelView } from '../../services/markets-view.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { popOut } from '../market-panel/pop-out.ts';
import '../market-panel/market-panel.ts';
import template from './markets-page.html?raw';
import style from './markets-page.css?raw';

const CONTEXT_MS = 15_000;

/** Every market panel in full, and a button that opens them all as windows. */
export class MarketsPage extends BaseComponent {
  private readonly onChange = () => this.publish();
  private published = -Infinity;

  constructor() {
    super(template, style);
  }

  init() {
    this.querySelector('.grid')!.innerHTML = PANELS.map((p) => `<market-panel panel="${p.id}"></market-panel>`).join('');
    this.querySelector('.source')!.innerHTML =
      `${PRICED_BY} Prices: Binance and <a href="https://www.coingecko.com" target="_blank" rel="noopener">CoinGecko</a>.`;
    this.querySelector('.all')!.addEventListener('click', () => {
      const blocked = popOut(PANELS.map((p) => p.id));
      const note = this.querySelector('.note')!;
      note.classList.toggle('warn', blocked > 0);
      note.textContent = blocked
        ? `Your browser blocked ${blocked} of ${PANELS.length} windows. Allow pop-ups for this site, then press the button again.`
        : 'Drag the windows to any monitor. Each one reopens where you left it.';
    });
  }

  connected() {
    this.published = -Infinity;
    marketsStore.addEventListener('change', this.onChange);
    this.publish();
  }

  disconnectedCallback() {
    marketsStore.removeEventListener('change', this.onChange);
  }

  /** What the page shows, for the assistant; prices move every second, so not on every message. */
  private publish() {
    const { message } = marketsStore.getState();
    if (!message || performance.now() - this.published < CONTEXT_MS) return;
    this.published = performance.now();
    const part = (['pulse', 'sectors', 'regions', 'funds'] as const).flatMap((id) =>
      panelView(id, message, 'stocks').rows.map((r) => ({
        label: `${r.label}, 24 hours`, value_text: r.cells[0].text, value: null, unit: null, glossary: null,
        kind: r.key === 'FUND' ? ('forward_paper' as const) : ('estimate' as const),
      }))
    );
    publishContext(this, 'markets', { as_of: message.ts, numbers: part, notes: [PRICED_BY] });
  }
}

customElements.define('markets-page', MarketsPage);
