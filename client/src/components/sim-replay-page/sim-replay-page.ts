import type { SimReplay } from '../../../../contract/types.ts';
import { BaseComponent } from '../../core/base-component.ts';
import { Api } from '../../services/api.ts';
import { escapeHtml as e, money, pct, trend } from '../../services/format.ts';
import { publishContext } from '../../services/page-context-dom.ts';
import { unavailablePart } from '../../services/page-context.ts';
import { replayPart } from '../../services/sim-context.ts';
import {
  clockText, dayOf, DEFAULT_SPEED, endingText, lastHour, moneyStory, picks, Player, plural, SPEEDS, speedLabel, type Frame, type SimTile,
} from '../../services/sim-view.ts';
import { loadMessage } from '../../services/pool-view.ts';
import { sharpe } from '../../services/trainees-view.ts';
import { messageHtml, tilesHtml } from '../pool-markup.ts';
import '../sim-chart/sim-chart.ts';
import type { SimChart } from '../sim-chart/sim-chart.ts';
import pool from '../../styles/pool.css?raw';
import sims from '../../styles/sims.css?raw';
import template from './sim-replay-page.html?raw';
import style from './sim-replay-page.css?raw';

const HOUR_MS = 3_600_000;
const DRAW_EVERY_MS = 100;
const EVENTS = 12;

/**
 * One simulated fund, replayed. The clock runs at the chosen multiple of real time; the page shows the fund exactly as
 * it stood at that hour (sim-view.ts Player), so nothing on it knows what comes next.
 */
export class SimReplayPage extends BaseComponent {
  /** Set by the router. */
  batch = '';
  run = '';
  /** Instead of batch and run, for one fund of a study. */
  study = '';
  fund = '';
  private readonly api = new Api(document.baseURI);
  private player: Player | null = null;
  private hour = 0;
  private speed = DEFAULT_SPEED;
  private playing = false;
  private frame = 0;
  private ticked = 0;
  private drawn = 0;

  constructor() {
    super(template, pool + sims + style);
  }

  init() {
    this.delegate('click', '[data-act="play"]', () => this.play(!this.playing));
    this.delegate('click', '[data-act="next"]', () => this.player && this.seek(this.player.next(this.hour)));
    this.delegate('click', '[data-act="start"]', () => this.seek(0));
    this.delegate('change', 'select[name="speed"]', (_ev, el) => (this.speed = Number((el as HTMLSelectElement).value)));
    this.delegate('input', 'input[type="range"]', (_ev, el) => this.seek(Number((el as HTMLInputElement).value)));
  }

  connected() {
    document.title = this.study ? `Simulated fund ${this.fund} · Trading Agents` : `Simulation ${this.batch}, run ${this.run} · Trading Agents`;
    this.querySelector('h1')!.textContent = this.study ? `Replay of fund ${this.fund}` : `Replay of run ${this.run}`;
    const up = this.querySelector<HTMLAnchorElement>('.up-link')!;
    up.href = this.home;
    up.textContent = this.study ? 'All its funds' : `Simulation ${this.batch}`;
    if (!this.player) void this.load();
  }

  disconnectedCallback() {
    this.play(false);
  }

  private get home(): string {
    return this.study ? `/simulations/many/${encodeURIComponent(this.study)}` : `/simulations/${encodeURIComponent(this.batch)}`;
  }

  private async load() {
    const r = await (this.study ? this.api.studyFund(this.study, this.fund) : this.api.simulationReplay(this.batch, this.run));
    if (!this.isConnected) return;
    if (r.state !== 'ok') {
      const m = r.state === 'missing' ? { title: 'Nothing to replay', text: 'This run has not finished, or it was deleted.' } : loadMessage(r.state, 'The replay');
      this.querySelector('.notice')!.innerHTML = messageHtml(m);
      publishContext(this, 'replay', unavailablePart(m));
      return;
    }
    this.player = new Player(r.data);
    this.setUp(r.data);
    this.draw();
  }

  private setUp(r: SimReplay) {
    const $ = <T extends HTMLElement>(s: string) => this.querySelector<T>(s)!;
    $('.content').hidden = false;
    $('.transport').style.top = `${document.querySelector<HTMLElement>('app-header')?.offsetHeight ?? 0}px`;   // stays under the header
    $('.picks').innerHTML = picks(r.outcome)
      .map((p) => `<a href="${this.home}/${p.n}"${p.n === r.n ? ' aria-current="page"' : ''}>${e(p.label)}</a>`)
      .join('');
    $('select').innerHTML = SPEEDS.map((s) => `<option value="${s}"${s === this.speed ? ' selected' : ''}>${e(speedLabel(s, r.days))}</option>`).join('');
    $<HTMLInputElement>('input[type="range"]').max = String(lastHour(r));
    $('.agents-panel').hidden = !r.rooms.length;          // a study's agents trained before its funds started
    const end = lastHour(r) / 24;
    const upTo = (values: number[]) => values.slice(0, end + 1).map((v, d): [number, number] => [d, v]);
    this.querySelector<SimChart>('sim-chart')!.data = {
      label: `Money left by day in run ${r.n}`,
      days: r.days,
      lines: [
        { key: 'before', label: 'Before costs', role: 'second', points: upTo(r.nav.map((v, d) => v + r.costs[d])) },
        { key: 'money', label: 'Money left', role: 'main', points: upTo(r.nav) },
      ],
      level: r.close_level > 0 ? { value: r.close_level, label: 'The fund closes below this' } : undefined,
    };
    $('[data-testid="note"]').innerHTML = `<strong>Simulated money on a made-up market, not a result of the fund.</strong> Its trading days are shuffled from ${e(r.drawn_from[0])} to ${e(r.drawn_from[1])}, days none of its agents trained on.`;
  }

  private play(on: boolean) {
    if (!this.player) return;
    if (on && this.hour >= lastHour(this.player.replay)) this.seek(0);
    this.playing = on;
    this.querySelector('[data-act="play"]')!.textContent = on ? 'Pause' : 'Play';
    cancelAnimationFrame(this.frame);
    if (!on) return;
    this.ticked = performance.now();
    this.frame = requestAnimationFrame(this.tick);
  }

  private readonly tick = (now: number) => {
    const end = lastHour(this.player!.replay);
    this.hour = Math.min(end, this.hour + (Math.max(0, now - this.ticked) * this.speed) / HOUR_MS);
    this.ticked = now;
    if (now - this.drawn >= DRAW_EVERY_MS || this.hour >= end) {
      this.drawn = now;
      this.draw();
    }
    if (this.hour >= end) this.play(false);
    else this.frame = requestAnimationFrame(this.tick);
  };

  private seek(hour: number) {
    this.hour = hour;
    this.draw();
  }

  private put(selector: string, html: string) {
    const el = this.querySelector<HTMLElement>(selector)!;
    if (el.dataset.shown === html) return;
    el.dataset.shown = html;
    el.innerHTML = html;
  }

  private draw() {
    const p = this.player;
    if (!p) return;
    const r = p.replay;
    const f = p.at(this.hour);
    const clock = clockText(r, this.hour);
    this.put('[data-testid="clock"]', e(`${clock.day} · ${clock.time}`));
    const range = this.querySelector<HTMLInputElement>('input[type="range"]')!;
    range.value = String(Math.floor(this.hour));
    range.setAttribute('aria-valuetext', clock.day);
    const tiles = tilesOf(r, f);
    this.put('[data-testid="tiles"]', tilesHtml(tiles, 'replay'));
    this.querySelector<SimChart>('sim-chart')!.playhead = f.day;

    const ending = this.querySelector<HTMLElement>('.ending')!;
    ending.hidden = !f.over;
    ending.classList.toggle('warn', !r.summary.survived);
    this.querySelector<HTMLElement>('.story')!.hidden = !f.over;
    if (f.over) {
      this.put('.ending', e(endingText(r)));
      this.put('.lines', storyHtml(p));
    }

    this.put('[data-testid="training"]', `${plural(f.training, 'agent')} at work, ${f.tries.toLocaleString('en-US')} strategies tried so far, ${plural(f.graduates, 'agent')} passed and ${f.gaveUp.toLocaleString('en-US')} replaced.`);
    this.put('.rooms', f.rooms.map((room) => `<div><h3>${e(room.name)} <span class="muted">${e(room.families)}</span></h3><div class="cells">${room.agents
      .map((a) => `<div class="cell ${a.stage === 'graduated' ? 'graduated' : a.working ? 'working' : ''}"><strong class="num">${a.stage === 'graduated' ? 'Passed' : a.score === null ? 'Learning' : `Score ${sharpe(a.score)}`}</strong><span title="${e(a.family)}">${e(a.family)}</span><span class="num">${plural(a.generations, 'lesson')}</span></div>`)
      .join('')}</div></div>`).join(''));
    this.put('.events', p.events(this.hour, EVENTS).map(([d, kind, text]) => `<li><time class="num">Day ${d}</time><span class="${e(kind)}">${e(text)}</span></li>`).join('') || '<li><span></span><span class="muted">Nothing yet.</span></li>');
    this.put('.strategies', strategiesHtml(f));
    this.put('[data-testid="trades"]', `${plural(f.tradesSoFar, 'trade')} so far, ${f.open.length.toLocaleString('en-US')} open now.${r.trade_count > r.trades.length ? ` This replay lists the first ${r.trades.length.toLocaleString('en-US')} of ${r.trade_count.toLocaleString('en-US')}.` : ''}`);
    this.put('.trades', tradesHtml(f));
    if (!this.playing || f.over) publishContext(this, 'replay', replayPart(r, tiles, f, this.study ? { title: `Simulated fund ${r.n}`, up: this.home } : undefined));
  }
}

function tilesOf(r: SimReplay, f: Frame): SimTile[] {
  const invested = f.strategies.reduce((t, s) => t + s.inIt, 0);
  return [
    { label: 'Money left', value: money(f.money), sub: `started with ${money(r.nav[0])}`, tone: trend(f.money - r.nav[0], 1) },
    { label: 'Made by trading', value: money(f.trading, { signed: true }), sub: `${money(invested)} in strategies now`, tone: trend(f.trading, 0.5) },
    { label: 'Costs paid', value: money(f.costs), sub: r.costs_monthly.monthly > 0 ? `${money(r.costs_monthly.monthly)} a month` : 'no costs entered in Settings' },
    ...(r.rooms.length ? [{ label: 'Agents training', value: String(f.training), sub: `${f.tries.toLocaleString('en-US')} strategies tried` }] : []),
    { label: 'Bitcoin (made up)', value: money(f.btc), sub: `${pct(f.btcChange)} since the start`, tone: trend(f.btcChange, 0.0005) },
  ];
}

function strategiesHtml(f: Frame): string {
  const rows = f.strategies.map((s) => `<tr><td><strong>${e(s.name)}</strong><br><span class="muted">${e(s.who)}</span></td><td>${e(s.floor)}</td><td>${e(s.status)}</td><td class="r num">${e(money(s.inIt))}</td><td class="r num ${trend(s.made, 0.5)}">${e(money(s.made, { signed: true }))}</td></tr>`);
  if (Math.abs(f.other) >= 0.5) rows.push(`<tr><td colspan="4" class="muted">Hedges and the cost of moving money</td><td class="r num ${trend(f.other, 0.5)}">${e(money(f.other, { signed: true }))}</td></tr>`);
  return rows.length
    ? `<table aria-label="Strategies in the fund"><thead><tr><th>Strategy name</th><th>Floor</th><th>Status</th><th class="r">Money in it</th><th class="r">Made so far</th></tr></thead><tbody>${rows.join('')}</tbody></table>`
    : '<p class="none">None yet.</p>';
}

function tradesHtml(f: Frame): string {
  const when = (h: number | null) => (h === null ? 'open' : `Day ${dayOf(h)}`);
  const rows = [...f.open, ...f.closed].map((t) => `<tr><td>${e(t.strategy)}</td><td>${e(t.side)}</td><td class="r num">${e(money(t.size))}</td><td class="num">${when(t.opened)}</td><td class="num">${t.side === 'Changed size' ? '' : when(t.closed)}</td><td class="r num ${trend(t.made, 0.5)}">${t.made === null ? '' : e(money(t.made, { signed: true, decimals: Math.abs(t.made) < 10 ? 2 : 0 }))}</td></tr>`);
  return rows.length
    ? `<table aria-label="Trades"><thead><tr><th>Strategy name</th><th>Side</th><th class="r">Size</th><th>Opened</th><th>Closed</th><th class="r">Made</th></tr></thead><tbody>${rows.join('')}</tbody></table>`
    : `<p class="none">${f.strategies.some((s) => s.inIt > 0) ? 'No new trades yet. The money is in a strategy that opened its position before the traders joined and still holds it.' : 'None yet. The traders wait until a strategy has proved itself.'}</p>`;
}

function storyHtml(p: Player): string {
  const lines = moneyStory(p);
  const top = Math.max(1, ...lines.map((l) => Math.abs(l.amount)));
  return lines.map((l) => `<div><span>${e(l.label)}</span><span class="bar" aria-hidden="true"><i class="${l.amount < 0 ? 'loss' : 'gain'}" style="width:${(50 * Math.abs(l.amount)) / top}%"></i></span><b class="num">${e(money(l.amount, { signed: true }))}</b></div>`).join('') || '<p class="muted">Nothing was made, lost or paid.</p>';
}

customElements.define('sim-replay-page', SimReplayPage);
