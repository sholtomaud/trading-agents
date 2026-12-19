/**
 * The Trading floor page as plain data. The server sends a `FloorSnapshot` (GET /api/floor, and
 * in the stream's snapshot); this marks its positions to the newest `price` the page has, with the
 * same formulas as server/trading_agents/floor.py, so exposure and unrealised P&L tick with every
 * price without a reload. Every intraday number is an estimate; official marks stay daily.
 */
import type { AgentState, FloorPosition, FloorSnapshot, PriceData, Status } from '../../../contract/types.ts';

type FeedState = Status['feed'];
import { formatEventTime, money, pct, price as priceText, type Trend, trend } from './format.ts';

export interface PriceTick {
  close: number;
  /** When the price reached the server (the envelope time of its `price` message). */
  at: string;
}

/** The newest price per symbol: from the floor snapshot or from the stream, whichever arrived later. */
export function latestPrices(
  floor: FloorSnapshot | null,
  prices: Record<string, PriceData>,
  priceAt: Record<string, string>
): Record<string, PriceTick> {
  const out: Record<string, PriceTick> = {};
  for (const p of floor?.prices ?? []) out[p.symbol] = { close: p.close, at: p.received_at };
  for (const [symbol, p] of Object.entries(prices)) {
    const at = priceAt[symbol] ?? p.t;
    const known = out[symbol];
    if (!known || Date.parse(at) >= Date.parse(known.at)) out[symbol] = { close: p.close, at };
  }
  return out;
}

export interface LiveTotals {
  equity: number | null;
  markEquity: number;
  peakEquity: number;
  unrealised: number | null;
  gross: number | null;
  net: number | null;
  leverage: number | null;
  grossRef: number;
  leverageRef: number | null;
  drawdown: number;
}

export interface LiveFloor {
  live: boolean;
  /** Seconds since the oldest symbol's latest price; null with no price at all. */
  ageSeconds: number | null;
  ages: Record<string, number>;
  agents: AgentState[];
  totals: LiveTotals;
}

const sign = (p: FloorPosition) => (p.side === 'short' ? -1 : 1);

function remark(a: AgentState, fresh: Record<string, number>, live: boolean): AgentState {
  const positions = a.positions.map((p) => {
    const px = live ? fresh[p.symbol] : undefined;
    return px === undefined
      ? { ...p, price: null, exposure: null, unrealised_pnl: null }
      : { ...p, price: px, exposure: Math.abs(p.units * px), unrealised_pnl: sign(p) * p.units * (px - p.ref_price) };
  });
  const priced = live && a.state !== 'waiting' && positions.every((p) => p.price !== null) && a.base_equity !== null;
  let intraday: number | null = null;
  let unreal: number | null = null;
  let gross: number | null = null;
  let net: number | null = null;
  let lev: number | null = null;
  if (priced) {
    unreal = positions.reduce((s, p) => s + p.unrealised_pnl!, 0);
    intraday = a.base_equity! + unreal;
    gross = positions.reduce((s, p) => s + p.exposure!, 0);
    net = positions.reduce((s, p) => s + sign(p) * p.units * p.price!, 0);
    lev = intraday > 0 ? gross / intraday : null;
  }
  const nowEq = intraday ?? a.mark_equity;
  let drawdown: number | null = null;
  if (nowEq !== null && a.peak_equity !== null) {
    const top = Math.max(a.peak_equity, nowEq);
    drawdown = top > 0 ? 1 - nowEq / top : 0;
  }
  return {
    ...a,
    positions,
    intraday_equity: intraday,
    unrealised_pnl: unreal,
    gross_exposure: gross,
    net_exposure: net,
    leverage: lev,
    drawdown,
  };
}

/** The floor marked to `ticks` at `now` (ms). */
export function liveFloor(
  floor: FloorSnapshot,
  ticks: Record<string, PriceTick>,
  now: number,
  feed: FeedState | null
): LiveFloor {
  const ages: Record<string, number> = {};
  const fresh: Record<string, number> = {};
  for (const [symbol, t] of Object.entries(ticks)) {
    ages[symbol] = Math.max(0, Math.floor((now - Date.parse(t.at)) / 1000));
    if (ages[symbol] <= floor.live_for_seconds) fresh[symbol] = t.close;
  }
  const ageList = Object.values(ages);
  const live = feed !== 'down' && Object.keys(fresh).length > 0;
  const agents = floor.agents.map((a) => remark(a, fresh, live));
  const capital = new Map(floor.ledger.map((r) => [r.trial_id, r.equity]));
  const everyLive = live && agents.length > 0 && agents.every((a) => a.state === 'waiting' || a.intraday_equity !== null);
  const sum = (f: (a: AgentState) => number | null) => agents.reduce((s, a) => s + (f(a) ?? 0), 0);
  const equity = everyLive ? sum((a) => a.intraday_equity ?? capital.get(a.trial_id) ?? 0) : null;
  const gross = everyLive ? sum((a) => a.gross_exposure) : null;
  const t = floor.totals;
  const nowEq = equity ?? t.mark_equity;
  const top = Math.max(t.peak_equity, nowEq);
  return {
    live,
    ageSeconds: ageList.length ? Math.max(...ageList) : null,
    ages,
    agents,
    totals: {
      equity,
      markEquity: t.mark_equity,
      peakEquity: t.peak_equity,
      unrealised: everyLive ? sum((a) => a.unrealised_pnl) : null,
      gross,
      net: everyLive ? sum((a) => a.net_exposure) : null,
      leverage: gross !== null && equity ? gross / equity : null,
      grossRef: t.gross_exposure_ref,
      leverageRef: t.leverage_ref,
      drawdown: top > 0 ? Math.max(0, 1 - nowEq / top) : 0,
    },
  };
}

/** The next UTC close of an engine bar of `everySeconds` after `now` (ms). */
export function nextDecision(now: number, everySeconds: number): { at: number; inMs: number } {
  const step = everySeconds * 1000;
  const at = (Math.floor(now / step) + 1) * step;
  return { at, inMs: at - now };
}

const pad = (n: number) => String(n).padStart(2, '0');

/** `30m 00s` under an hour, `14h 30m` from an hour. */
export function countdown(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  if (s >= 3600) return `${Math.floor(s / 3600)}h ${pad(Math.floor((s % 3600) / 60))}m`;
  return `${Math.floor(s / 60)}m ${pad(s % 60)}s`;
}

export function ageText(seconds: number | null): string {
  if (seconds === null) return 'no price yet';
  if (seconds < 120) return `${seconds} s ago`;
  if (seconds < 7200) return `${Math.floor(seconds / 60)} min ago`;
  return `${Math.floor(seconds / 3600)} h ago`;
}

export interface Gauge {
  /** Where the value sits on the bar, 0 to 1. */
  fraction: number;
  /** Where the limit mark sits, 0 to 1. */
  limitAt: number;
  over: boolean;
}

/** A bar that runs to the larger of 4/3 x the limit and the value, with the limit marked on it. */
export function gauge(value: number | null, limit: number): Gauge {
  const v = value ?? 0;
  const max = Math.max(limit * (4 / 3), v);
  return { fraction: Math.min(v / max, 1), limitAt: limit / max, over: value !== null && value > limit };
}

// ------------------------------------------------------------------------------- page model

export interface AgentRow {
  id: string;
  name: string;
  engine: string;
  state: AgentState['state'];
  stateLabel: string;
  position: string;
  next: string;
  nextAt: string;
  waitingFor: string;
  exposure: string;
  net: string;
  unrealised: string;
  unrealisedTone: Trend;
  unrealisedSince: string;
  leverage: string;
  priceAge: string;
}

export interface RiskGauge {
  label: string;
  value: string;
  sub: string;
  limit: string;
  gauge: Gauge;
}

export interface Stat {
  label: string;
  value: string;
  sub: string;
  tone: Trend;
}

export interface LedgerLine {
  name: string;
  total: boolean;
  cashIn: string;
  fees: string;
  realised: string;
  realisedTone: Trend;
  unrealised: string;
  unrealisedTone: Trend;
  funding: string;
  fundingNote: string | null;
  equity: string;
  deployed: string;
  cash: string;
  basis: string;
}

export interface BreachLine {
  title: string;
  value: string;
  since: string;
  message: string;
}

export interface FloorView {
  banner: { live: boolean; text: string };
  advisory: string;
  stats: Stat[];
  risk: RiskGauge[];
  agents: AgentRow[];
  ledger: LedgerLine[];
  breaches: BreachLine[];
}

const ENGINE: Record<string, string> = { velez_gate: 'Velez agent', trend: 'Trend', carry: 'Carry · market-neutral' };
const STATE: Record<AgentState['state'], string> = { waiting: 'Waiting', flat: 'Flat', in_position: 'In position' };
const coin = (symbol: string) => symbol.replace(/USDT$/, '');
const times = (x: number | null) => (x === null ? '—' : `${x.toFixed(2)}×`);
const unsigned = (x: number | null) => pct(x, { signed: false });
const cents = (x: number | null) => money(x, { decimals: 2 });
const signedCents = (x: number | null) => money(x, { decimals: 2, signed: true });
const hhmm = (ms: number) => {
  const d = new Date(ms);
  return `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())} UTC`;
};

function positionText(a: AgentState): string {
  if (a.state === 'waiting') return 'Waiting for the first complete day';
  if (!a.positions.length) return a.engine === 'velez_gate' ? 'No open position' : 'In cash';
  if (a.engine === 'carry') {
    const coins = [...new Set(a.positions.map((p) => coin(p.symbol)))];
    const side = a.positions.filter((p) => p.side === 'long').reduce((s, p) => s + p.entry_notional, 0);
    return `Long spot / short perp ${coins.join(', ')} · ${money(side)} each side at entry`;
  }
  return a.positions
    .map((p) => {
      const what = `${p.side === 'short' ? 'Short' : 'Long'} ${p.units.toFixed(4)} ${coin(p.symbol)}`;
      return p.pnl_since === 'entry'
        ? `${what} from ${priceText(p.entry_price)}`
        : `${what} (last rebalance ${priceText(p.entry_price)})`;
    })
    .join(' · ');
}

function metricText(metric: string, x: number): string {
  return metric === 'gross_leverage' ? times(x) : unsigned(x);
}

export function floorView(
  floor: FloorSnapshot,
  ticks: Record<string, PriceTick>,
  now: number,
  feed: FeedState | null
): FloorView {
  const f = liveFloor(floor, ticks, now, feed);
  const t = f.totals;
  const sim = floor.simulated_prices ? 'Simulated prices (the fake feed replays recorded closes). ' : '';
  const banner = f.live
    ? {
        live: true,
        text: `${sim}Intraday estimate from live prices (${ageText(f.ageSeconds)}); official marks are daily.`,
      }
    : {
        live: false,
        text:
          `${sim}No live prices` +
          (f.ageSeconds !== null ? ` (last price ${ageText(f.ageSeconds)})` : '') +
          ': intraday numbers are hidden; official marks are daily.',
      };
  const where = f.live ? 'intraday estimate' : 'at entry prices / last close, no live prices';
  const lev = t.leverage ?? t.leverageRef;
  const worst = f.agents
    .filter((a) => a.drawdown !== null)
    .reduce<AgentState | null>((w, a) => (w === null || a.drawdown! > w.drawdown! ? a : w), null);
  const limits = floor.limits;
  const risk: RiskGauge[] = [
    {
      label: 'Floor gross leverage',
      value: times(lev),
      sub: where,
      limit: `limit ${times(limits.max_gross_leverage)}`,
      gauge: gauge(lev, limits.max_gross_leverage),
    },
    {
      label: 'Floor drawdown',
      value: unsigned(t.drawdown),
      sub: `from the ${money(t.peakEquity)} peak of the summed daily marks`,
      limit: `limit ${unsigned(limits.max_floor_drawdown)}`,
      gauge: gauge(t.drawdown, limits.max_floor_drawdown),
    },
    {
      label: 'Worst trial drawdown',
      value: worst ? unsigned(worst.drawdown) : '—',
      sub: worst ? worst.name : 'no completed day yet',
      limit: `limit ${unsigned(limits.max_trial_drawdown)}`,
      gauge: gauge(worst?.drawdown ?? null, limits.max_trial_drawdown),
    },
  ];
  const stats: Stat[] = [
    {
      label: 'Floor equity',
      value: money(t.equity ?? t.markEquity),
      sub: t.equity !== null ? 'intraday estimate' : 'last daily marks',
      tone: 'flat',
    },
    {
      label: 'Gross exposure',
      value: money(t.gross ?? t.grossRef),
      sub: t.gross !== null ? 'intraday estimate' : 'at entry prices / last close',
      tone: 'flat',
    },
    {
      label: 'Net exposure',
      value: t.net === null ? '—' : money(t.net),
      sub: t.net === null ? 'needs live prices' : 'hedged legs net out',
      tone: 'flat',
    },
    {
      label: 'Unrealised P&L',
      value: t.unrealised === null ? '—' : signedCents(t.unrealised),
      sub: t.unrealised === null ? 'needs live prices' : 'intraday estimate',
      tone: trend(t.unrealised),
    },
  ];
  const agents: AgentRow[] = f.agents.map((a) => {
    const next = nextDecision(now, a.decision_every_seconds);
    const symbols = [...new Set(a.positions.map((p) => p.symbol))];
    const age = symbols.length && symbols.every((s) => s in f.ages) ? Math.max(...symbols.map((s) => f.ages[s])) : null;
    return {
      id: a.trial_id,
      name: a.name,
      engine: ENGINE[a.engine] ?? a.engine,
      state: a.state,
      stateLabel: STATE[a.state],
      position: positionText(a),
      next: a.state === 'waiting' ? 'after the first day' : `in ${countdown(next.inMs)}`,
      nextAt: a.state === 'waiting' ? '' : hhmm(next.at),
      waitingFor: a.waiting_for,
      exposure: a.gross_exposure === null ? '—' : money(a.gross_exposure),
      net: a.net_exposure === null ? '—' : money(a.net_exposure),
      unrealised: a.unrealised_pnl === null ? '—' : signedCents(a.unrealised_pnl),
      unrealisedTone: trend(a.unrealised_pnl),
      unrealisedSince: !a.positions.length
        ? 'no position'
        : a.positions.some((p) => p.pnl_since === 'last_close')
          ? 'since the last close'
          : 'since entry',
      leverage: times(a.leverage),
      priceAge: symbols.length ? ageText(age) : '—',
    };
  });
  const ledger: LedgerLine[] = floor.ledger.map((r) => {
    const a = f.agents.find((x) => x.trial_id === r.trial_id);
    const unreal = r.trial_id === null ? t.unrealised : (a?.unrealised_pnl ?? null);
    return {
      name: r.name,
      total: r.trial_id === null,
      cashIn: cents(r.cash_in),
      fees: cents(r.fees_paid),
      realised: r.realised_pnl === null ? 'n/a' : signedCents(r.realised_pnl),
      realisedTone: trend(r.realised_pnl),
      unrealised: unreal === null ? '—' : signedCents(unreal),
      unrealisedTone: trend(unreal),
      // n/a: there is funding but it cannot be separated exactly; —: the engine pays none.
      funding: r.funding !== null ? signedCents(r.funding) : r.funding_note ? 'n/a' : '—',
      fundingNote: r.funding_note,
      equity: cents(r.equity),
      deployed: cents(r.deployed),
      cash: cents(r.cash),
      basis: r.basis,
    };
  });
  const names = new Map(floor.agents.map((a) => [a.trial_id, a.name]));
  const breaches = floor.breaches.map((b) => ({
    title: `${b.trial_id ? (names.get(b.trial_id) ?? b.trial_id) : 'Floor'} · ${b.metric === 'gross_leverage' ? 'gross leverage' : 'drawdown'}`,
    value: `${metricText(b.metric, b.value)} over ${metricText(b.metric, b.limit)}`,
    since: formatEventTime(b.since),
    message: b.message,
  }));
  return { banner, advisory: floor.advisory, stats, risk, agents, ledger, breaches };
}

