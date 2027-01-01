/**
 * The Fund page as plain data: what the fund is worth and why, what it spends, and each floor with its agents.
 *
 * Every number is from the same daily close, so the sums add up: started with + money the owner added + trading +
 * spending = worth. What prices did since that close is a sum of its own, and only while the feed is live.
 */
import type { CostLine, FloorDetail, FloorSummary, Fund, Holding, LiveMessage, Overnight, Owner, TraderSummary, Treasury } from '../../../contract/types.ts';
import type { LineChartData } from '../components/line-chart/line-chart.ts';
import { money, pct, trend, type Trend } from './format.ts';
import { pctPoints } from './pool-view.ts';

export interface FundPageData {
  fund: Fund;
  details: FloorDetail[];
  treasury: Treasury | null;
  owner: Owner | null;
  overnight: Overnight | null;
  live: LiveMessage | null;
}

export interface Sum {
  label: string;
  value: string;
  tone: Trend;
  /** Its definition's key, or empty where the label says it all. */
  glossary: string;
  num: number | null;
}

export interface Check {
  label: string;
  text: string;
  status: 'ok' | 'warn' | 'bad' | 'info' | 'unknown';
}

export interface SpendLine {
  label: string;
  monthly: string;
  last30: string;
}

export interface Row {
  id: string;
  name: string;
  href: string;
  worth: string;
  pnl: string;
  pct: string;
  tone: Trend;
  doing: string;
}

export interface FloorRow extends Row {
  /** Since the last close at live prices; empty without a live feed. */
  live: string;
  liveTone: Trend;
  agents: Row[];
}

export interface FundPageView {
  worth: string;
  worthAt: string;
  result: string;
  tone: Trend;
  /** Why not to read much into the result yet, or null. */
  early: string | null;
  sums: Sum[];
  checks: Check[];
  spending: { lines: SpendLine[]; monthly: string; last30: string; fees: string | null } | null;
  hasLive: boolean;
  floors: FloorRow[];
  lab: string;
  chart: LineChartData | null;
}

const day = new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric', year: 'numeric' });
const date = (d: string) => day.format(new Date(`${d.slice(0, 10)}T00:00:00Z`));
const signed = (v: number | null | undefined) => money(v, { signed: true });
const sameDay = (a: string | null, b: string | null) => (a?.slice(0, 10) ?? null) === (b?.slice(0, 10) ?? null);

/** The live fund, if its prices are current and it starts from the close the page shows. */
function liveNow(m: LiveMessage | null, asOf: string | null) {
  const f = m?.fund;
  return m && m.live && m.feed_kind !== 'none' && f && f.pnl !== null && sameDay(f.mark_date, asOf) ? f : null;
}

/** Under half a percent of an agent's money is left out. */
const matters = (h: Holding) => h.weight >= 0.005;

/** What an agent holds: a strategy by name, or several with their shares. */
function holdingText(holdings: Holding[]): string {
  const held = holdings.filter(matters);
  if (!held.length) return 'In cash';
  if (held.length === 1 && held[0].weight >= 0.995) return held[0].strategy_name;
  return held.map((h) => `${Math.round(h.weight * 100)}% ${h.strategy_name}`).join(', ');
}

function agentRow(t: TraderSummary, floor: string): Row {
  return {
    id: t.id,
    name: t.name.startsWith(`${floor} `) ? t.name.slice(floor.length + 1) : t.name,
    href: `/traders/${encodeURIComponent(t.id)}`,
    worth: money(t.equity_now),
    pnl: signed(t.pnl),
    pct: pctPoints(t.forward.return_pct),
    tone: trend(t.pnl, 0.5),
    doing: holdingText(t.holdings),
  };
}

function floorRow(f: FloorSummary, detail: FloorDetail | undefined, live: number | null | undefined): FloorRow {
  const pnl = f.equity_now - f.capital;
  const traders = detail?.traders_list ?? [];
  const holding = traders.filter((t) => t.holdings.some(matters)).length;
  return {
    id: f.id,
    name: f.name,
    href: `/floors/${encodeURIComponent(f.id)}`,
    worth: money(f.equity_now),
    pnl: signed(pnl),
    pct: f.capital > 0 ? pct(pnl / f.capital) : '—',
    tone: trend(pnl, 0.5),
    live: live === undefined ? '' : money(live, { signed: true, decimals: 2 }),
    liveTone: trend(live),
    doing: traders.length ? `${holding} of ${traders.length} agents hold a strategy` : '',
    agents: traders.map((t) => agentRow(t, f.name)),
  };
}

function spendingView(t: Treasury): FundPageView['spending'] {
  const shown = (c: CostLine) => Math.abs(c.monthly) >= 0.005 || Math.abs(c.last_30d) >= 0.005;
  const fees = t.costs.find((c) => c.kind === 'exchange_fees');
  return {
    lines: t.costs
      .filter((c) => c.kind !== 'exchange_fees' && shown(c))
      .map((c) => ({ label: c.label, monthly: money(c.monthly), last30: money(c.last_30d) })),
    monthly: money(t.costs_monthly),
    last30: money(t.costs_30d),
    fees: fees && shown(fees) ? `Trading fees of ${money(fees.last_30d)} over the last 30 days are already inside each profit or loss.` : null,
  };
}

function checksView(owner: Owner | null, overnight: Overnight | null): Check[] {
  const out: Check[] = [];
  const trading = owner?.answers.find((a) => a.key === 'trading');
  if (trading) out.push({ label: 'Trading', text: trading.answer, status: trading.status });
  if (overnight) {
    const { status, text } = overnight.verdict;
    out.push({ label: 'Needs you', text: status === 'ok' ? `Nothing. ${text}` : text, status });
  }
  return out;
}

function chartView(o: Overnight | null): LineChartData | null {
  if (!o || o.value.length < 2) return null;
  const btc = o.value.filter((p) => p.btc != null).map((p): [string, number] => [p.date, p.btc as number]);
  const series: LineChartData['series'] = [{ key: 'fund', label: 'Your fund', points: o.value.map((p) => [p.date, p.fund]), tone: 'accent' }];
  if (btc.length >= 2) series.unshift({ key: 'btc', label: 'Same money in bitcoin', points: btc, tone: 'muted', dashed: true });
  return { label: 'What the fund was worth at each close, against the same money in bitcoin', format: 'money', height: 200, series };
}

function labLine(f: Fund): string {
  if (!f.lab?.enabled) return 'The lab is off, so no new agents are training.';
  const n = f.lab.agents.toLocaleString('en-US');
  return `${n} more agent${f.lab.agents === 1 ? ' is' : 's are'} training in the lab; ${f.lab.graduated.toLocaleString('en-US')} ${f.lab.graduated === 1 ? 'has' : 'have'} graduated.`;
}

export function fundPageView({ fund: f, details, treasury, owner, overnight, live }: FundPageData): FundPageView {
  const now = liveNow(live, f.as_of);
  const added = (owner?.flows ?? []).reduce((s, x) => s + x.usd, 0);
  const traded = f.equity_now - f.capital;
  // The treasury's worth is the fund's equity, plus the owner's money, less everything spent so far.
  const spent = treasury && owner && sameDay(treasury.as_of, f.as_of) ? f.equity_now + added - treasury.nav : null;
  const putIn = f.capital + added;
  const worth = f.equity_now + added - (spent ?? 0) + (now?.pnl ?? 0);
  const gain = worth - putIn;
  const start = f.curves.flatMap((c) => c.equity.slice(0, 1).map((p) => p[0])).sort()[0];
  const isNew = f.as_of === null || f.forward.days === 0;

  const sum = (label: string, num: number | null, glossary: string, tone: Trend = trend(num, 0.5)): Sum =>
    ({ label, value: num === null ? 'unknown' : signed(num), tone, glossary, num });
  const sums: Sum[] = [{ label: 'Started with', value: money(f.capital), tone: 'flat', glossary: '', num: f.capital }];
  if (Math.abs(added) >= 0.5) sums.push(sum(added > 0 ? 'You added' : 'You took out', added, '', 'flat'));
  sums.push(sum(traded <= -0.5 ? 'Lost by trading' : 'Made by trading', traded, 'pnl'));
  if (now) sums.push(sum('Since the last close', now.pnl, 'live_pnl'));
  sums.push(sum('Spent', spent === null ? null : 0 - spent, 'costs', 'flat'));
  sums.push({ label: 'Worth now', value: money(worth), tone: 'flat', glossary: 'nav', num: worth });

  const at = now ? `at ${live!.simulated ? 'simulated' : 'live'} prices` : f.as_of ? `at the close of ${date(f.as_of)}` : 'before its first close';
  const share = putIn > 0 ? ` (${pct(gain / putIn)})` : '';
  const since = start ? ` since it started on ${date(start)}` : '';
  const level = Math.abs(gain) < 0.5;
  return {
    worth: money(worth),
    worthAt: at + (spent === null ? ', before spending' : ''),
    result: isNew && level
      ? 'A new fund: its first day has not closed yet'
      : level ? `Level with what went in${since}` : `${gain > 0 ? 'Up' : 'Down'} ${money(Math.abs(gain))}${share}${since}`,
    tone: trend(gain, 0.5),
    early: f.judge_days !== undefined && !isNew && f.forward.days < f.judge_days
      ? `Day ${f.forward.days}. Trading results mean little before about day ${f.judge_days}.` : null,
    sums,
    checks: checksView(owner, overnight),
    spending: treasury ? spendingView(treasury) : null,
    hasLive: now !== null,
    floors: f.floors
      .slice()
      .sort((a, b) => b.equity_now - b.capital - (a.equity_now - a.capital))
      .map((x) => floorRow(x, details.find((d) => d.id === x.id), now ? (now.floors.find((l) => l.id === x.id)?.pnl ?? null) : undefined)),
    lab: labLine(f),
    chart: chartView(overnight),
  };
}
