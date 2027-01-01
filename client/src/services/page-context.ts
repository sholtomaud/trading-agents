/**
 * The page context (docs/ceo-plan.md, "Every page readable by an LLM"): what a page shows, as
 * data an assistant can read. Each builder takes the same data, or view model, the page renders,
 * so a number's `value_text` is the text on the screen. Pages publish the result through
 * page-context-dom.ts; page-context-publisher.ts merges the parts.
 */
import type {
  DirectiveState,
  FloorDetail,
  FloorRisk, FloorRiskCalls,
  Fund,
  Headline,
  Leaderboard,
  PageContext,
  PageEntity,
  PageLink,
  PageNumber,
  RunwayHistory,
  SettingsState,
  Strategy,
  Trader,
  Treasury,
  Trial,
  Status,
} from '../../../contract/types.ts';
import type { Loaded } from './api.ts';
import { activeDirectiveCount, floorLine, indicatorView, openAlerts } from './ceo-view.ts';
import { directiveRows } from './directive-form.ts';
import { kpis, type Kpi } from './home-view.ts';
import {
  fundTiles,
  floorTiles,
  runwayTiles,
  strategyTiles,
  traderTiles,
  treasuryCashStats,
  treasurySolvencyStats,
  type TileView,
} from './page-views.ts';
import type { FundPageView, Row } from './fund-page-view.ts';
import { floorLabel, leaderboardRow, pctPoints, rankFloors } from './pool-view.ts';
import { callRows } from './risk-calls-view.ts';
import { riskTiles } from './floor-risk-view.ts';
import { riskKpis } from './risk-view.ts';
import { costRows } from './treasury-view.ts';
import { sharpe } from './trainees-view.ts';
import { trialKpis, trialListRow } from './trial-view.ts';

/** Some of a context: what one source of data on the page adds. */
export type ContextPart = Partial<Omit<PageContext, 'path'>>;

const PAPER =
  'Trading figures are forward paper results: simulated trades on real market data, not real money.';

interface RouteInfo {
  pattern: RegExp;
  title: string;
  purpose: (id: string) => string;
  paper: boolean;
}

const ROUTES: RouteInfo[] = [
  { pattern: /^\/(?:ceo)?$/, title: 'Fund', purpose: () => 'How the fund is going: what it is worth and why, what it spends, and the profit or loss of each floor and agent.', paper: true },
  { pattern: /^\/floors$/, title: 'Compare floors', purpose: () => 'Both floors side by side, the top strategies across them, the lab and the gate settings.', paper: true },
  { pattern: /^\/details$/, title: 'Full report', purpose: () => "The CEO's glance view: the headline indicators with their status, the open alerts, one line per floor and the directives in force.", paper: true },
  { pattern: /^\/ceo\/treasury$/, title: 'Treasury', purpose: () => 'Real operating costs against paper trading income, the reserve the fund must keep and the daily cash flow.', paper: true },
  { pattern: /^\/ceo\/runway$/, title: 'Runway forecast', purpose: () => 'The Bayesian forecast of how many months the fund can pay its costs, with its uncertainty band and how it has moved.', paper: true },
  { pattern: /^\/ceo\/directives$/, title: 'Directives', purpose: () => "The CEO's directives to every agent, the breaches recorded against them, and a form to issue new ones.", paper: false },
  { pattern: /^\/ceo\/settings$/, title: 'Settings', purpose: () => "The owner's settings as forms: costs, risk limits, runway and alert thresholds, the assistant and the lab.", paper: false },
  { pattern: /^\/markets$/, title: 'Markets', purpose: () => 'The market around the fund: gainers, losers, sectors, regions, blue chips and funds. Display only.', paper: false },
  { pattern: /^\/markets\/([^/]+)$/, title: 'Market panel', purpose: (id) => `One market panel (${id}) in its own window. Display only.`, paper: false },
  { pattern: /^\/floor$/, title: 'Trading floor', purpose: () => 'Live positions, intraday exposure, the cash ledger and the risk manager of the seed trials.', paper: true },
  { pattern: /^\/floors\/([^/]+)$/, title: 'Floor', purpose: (id) => `One trading floor (${id}): its results, its traders and the strategy pool they draw from.`, paper: true },
  { pattern: /^\/strategies$/, title: 'Strategies', purpose: () => 'Every strategy in the pools, ranked on forward paper results.', paper: true },
  { pattern: /^\/strategies\/([^/]+)$/, title: 'Strategy', purpose: (id) => `One strategy (${id}): its forward results, its frozen backtest and the traders who hold it.`, paper: true },
  { pattern: /^\/traders\/([^/]+)$/, title: 'Trader', purpose: (id) => `One trader (${id}): its capital, results and the strategies it holds.`, paper: true },
  { pattern: /^\/trainees$/, title: 'Trainees', purpose: () => "The lab's trainee agents searching for strategies, room by room.", paper: true },
  { pattern: /^\/trainees\/([^/]+)$/, title: 'Trainee', purpose: (id) => `One trainee agent (${id}): its training curve, its test result and the gate verdict.`, paper: true },
  { pattern: /^\/simulations$/, title: 'Simulations', purpose: () => 'Simulations of the whole fund on made-up markets, at full compute speed: start a batch and compare earlier ones.', paper: false },
  { pattern: /^\/simulations\/many\/([^/]+)$/, title: 'Simulated funds', purpose: (id) => `Agents trained once on recorded prices, then thousands of simulated funds (study ${id}): how many stayed open, and what each floor, each agent and each cost did to the money.`, paper: false },
  { pattern: /^\/simulations\/many\/([^/]+\/[^/]+)$/, title: 'Replay', purpose: (id) => `One simulated fund (study and fund ${id}), replayed: its trades and its money day by day.`, paper: false },
  { pattern: /^\/simulations\/([^/]+)$/, title: 'Simulation', purpose: (id) => `One batch of simulated funds (${id}): how many stayed open, the spread of endings and every run.`, paper: false },
  { pattern: /^\/simulations\/([^/]+\/[^/]+)$/, title: 'Replay', purpose: (id) => `One simulated fund (batch and run ${id}), replayed: its agents training, its trades and its money day by day.`, paper: false },
  { pattern: /^\/trials$/, title: 'Trials', purpose: () => 'Every paper trial with its return, P&L and drawdown.', paper: true },
  { pattern: /^\/trials\/([^/]+)$/, title: 'Trial', purpose: (id) => `One paper trial (${id}): its equity curve, trades and open positions.`, paper: true },
  { pattern: /^\/risk$/, title: 'Risk', purpose: () => 'Drawdown, exposure, fees and funding for each trial and across them.', paper: true },
  { pattern: /^\/events$/, title: 'Events', purpose: () => 'The event log: trades, closes, alerts, breaches and errors, newest first.', paper: false },
];

/** What every page at `path` is, before its data arrives. */
export function routeBase(path: string): PageContext {
  const p = path.split('?')[0] || '/';
  for (const r of ROUTES) {
    const m = p.match(r.pattern);
    if (!m) continue;
    return {
      path: p,
      title: r.title,
      purpose: r.purpose(m[1] ? decodeURIComponent(m[1]) : ''),
      as_of: null,
      numbers: [],
      entities: [],
      links: [],
      notes: r.paper ? [PAPER] : [],
    };
  }
  return { path: p, title: 'Page not found', purpose: 'No page lives at this address.', as_of: null, numbers: [], entities: [], links: [], notes: [] };
}

const uniqueBy = <T>(items: T[], key: (t: T) => string): T[] => {
  const seen = new Set<string>();
  return items.filter((t) => {
    const k = key(t);
    if (seen.has(k)) return false;
    seen.add(k);
    return true;
  });
};

/** The base plus each part in order: lists append, a later title, purpose or as_of wins. */
export function mergeContext(base: PageContext, parts: ContextPart[]): PageContext {
  const c: PageContext = { ...base, numbers: [...base.numbers], entities: [...base.entities], links: [...base.links], notes: [...base.notes] };
  for (const p of parts) {
    if (p.title) c.title = p.title;
    if (p.purpose) c.purpose = p.purpose;
    if (p.as_of) c.as_of = p.as_of;
    c.numbers.push(...(p.numbers ?? []));
    c.entities.push(...(p.entities ?? []));
    c.links.push(...(p.links ?? []));
    c.notes.push(...(p.notes ?? []));
  }
  c.entities = uniqueBy(c.entities, (e) => `${e.kind}:${e.id}`);
  c.links = uniqueBy(c.links, (l) => l.href);
  c.notes = uniqueBy(c.notes, (n) => n);
  return c;
}

const num = (label: string, value_text: string, value: number | null, unit: string | null, kind: PageNumber['kind'], glossary: string | null = null): PageNumber => ({
  label,
  value_text,
  value,
  unit,
  kind,
  glossary,
});

/** Summary tiles as numbers: the shown text and the number behind it. */
export function tileNumbers(tiles: TileView[]): PageNumber[] {
  return tiles.map((t) => num(t.label, t.value, t.num, t.unit, t.kind, t.glossary ?? null));
}

/** A KPI row: only the shown text is known. */
export function kpiNumbers(items: Kpi[], kind: PageNumber['kind']): PageNumber[] {
  return items.map((k) => num(k.label, k.value, null, null, kind));
}

const floorEntity = (id: string, name = floorLabel(id)): PageEntity => ({ kind: 'floor', id, name, link: `/floors/${encodeURIComponent(id)}` });
const strategyEntity = (id: string, name: string): PageEntity => ({ kind: 'strategy', id, name, link: `/strategies/${encodeURIComponent(id)}` });
const traderEntity = (id: string, name: string): PageEntity => ({ kind: 'trader', id, name, link: `/traders/${encodeURIComponent(id)}` });
const trialEntity = (t: Trial): PageEntity => ({ kind: 'trial', id: t.id, name: t.name, link: `/trials/${encodeURIComponent(t.id)}` });

const unreachable = (state: string, notReady: string) => (state === 'offline' ? 'the server could not be reached' : notReady);

/** The CEO page: each indicator as its tile shows it, the alerts, the floors and the directives. */
export function ceoPart(h: Headline, fund: Loaded<Fund>, directives: Loaded<DirectiveState>): ContextPart {
  const numbers: PageNumber[] = [];
  const entities: PageEntity[] = [];
  const links: PageLink[] = [];
  const notes: string[] = [h.paper_note];
  for (const i of h.indicators) {
    const v = indicatorView(i);
    const kind: PageNumber['kind'] = i.key === 'runway' ? 'estimate' : i.paper ? 'forward_paper' : 'real';
    numbers.push(num(v.label, v.valueText, i.value, null, kind, v.glossary || null));
    links.push({ label: v.label, href: v.link });
    if (v.status !== 'ok') notes.push(`${v.label}: ${v.statusLabel}. ${v.detail}`.trim());
  }
  for (const a of openAlerts(h.alerts)) {
    entities.push({ kind: 'alert', id: String(a.id), name: `${a.level === 'critical' ? 'Critical' : 'Warning'}: ${a.message}`, link: null });
  }
  if (fund.state === 'ok') {
    for (const l of rankFloors(fund.data.floors).map(floorLine)) {
      entities.push(floorEntity(l.id, l.name));
      numbers.push(num(`${l.name} equity`, l.equity, fund.data.floors.find((f) => f.id === l.id)?.equity_now ?? null, 'USD', 'forward_paper', 'equity'));
    }
  } else {
    notes.push(`Floors unknown: ${unreachable(fund.state, 'the strategy pool is not ready yet')}.`);
  }
  if (directives.state === 'ok') {
    const c = activeDirectiveCount(directives.data);
    numbers.push(num('Directives in force', String(c.active), c.active, 'directives', 'count'));
    for (const d of directives.data.directives.filter((x) => x.active)) {
      entities.push({ kind: 'directive', id: String(d.id), name: d.summary, link: '/ceo/directives' });
    }
    if (c.openBreaches) notes.push(`${c.openBreaches} directive breach${c.openBreaches === 1 ? '' : 'es'} open.`);
  } else {
    notes.push(`Directives unknown: ${unreachable(directives.state, 'the treasury is not running yet')}.`);
  }
  links.push({ label: 'Directives', href: '/ceo/directives' });
  return { as_of: h.as_of, numbers, entities, links, notes };
}

const costKind = (source: string): PageNumber['kind'] => (source === 'config' ? 'config' : source === 'estimate' ? 'estimate' : 'real');

/** The treasury: paper income and real costs kept apart by `kind`, and each cost line. */
export function treasuryPart(t: Treasury): ContextPart {
  const numbers = tileNumbers([...treasuryCashStats(t), ...treasurySolvencyStats(t)]);
  const sorted = t.costs.slice().sort((a, b) => b.monthly - a.monthly);
  const rows = costRows(t.costs).rows;
  sorted.forEach((c, i) => numbers.push(num(`${c.label} (monthly)`, rows[i].monthly, c.monthly, 'USD', costKind(c.source), 'costs')));
  const notes = [t.paper_note];
  if (!t.costs.length) notes.push('No cost lines are reported: costs are unknown, not zero.');
  return {
    as_of: t.as_of,
    numbers,
    notes,
    links: [
      { label: 'Runway forecast', href: '/ceo/runway' },
      { label: 'Full report', href: '/details' },
    ],
  };
}

/** The runway forecast's tiles, its band note and its prior. */
export function runwayPart(h: RunwayHistory): ContextPart {
  const f = h.latest;
  if (!f) return { notes: ['No runway forecast has been run yet.'], links: [{ label: 'Treasury', href: '/ceo/treasury' }] };
  return {
    as_of: f.run_at,
    numbers: tileNumbers(runwayTiles(f)),
    notes: [f.note, `Prior: ${f.prior}`, `${h.history.length} earlier nightly forecasts are charted.`].filter(Boolean),
    links: [
      { label: 'Treasury', href: '/ceo/treasury' },
      { label: 'Full report', href: '/details' },
    ],
  };
}

/** The directives list: each directive as the table shows it, and the open breaches. */
export function directivesPart(s: DirectiveState): ContextPart {
  const entities = directiveRows(s.directives).map((r) => ({
    kind: 'directive',
    id: String(r.id),
    name: `#${r.id} ${r.type}: ${r.summary} (${r.state})`,
    link: '/ceo/directives',
  }));
  const open = s.breaches.filter((b) => b.cleared_at === null);
  const notes = open.length ? [`${open.length} breach${open.length === 1 ? '' : 'es'} open: ${open.map((b) => b.message).join('; ')}`] : ['No breach is open.'];
  return { entities, notes, links: [{ label: 'Full report', href: '/details' }] };
}

/** The settings forms: every number in force. */
export function settingsPart(s: SettingsState): ContextPart {
  const numbers = s.groups.flatMap((g) =>
    g.fields
      .filter((f) => typeof f.value === 'number')
      .map((f) => num(`${g.title}: ${f.label}`, `${f.value}${f.unit ? ` ${f.unit}` : ''}`, f.value as number, f.unit, 'config'))
  );
  return { numbers, links: [{ label: 'Full report', href: '/details' }] };
}

/** The Fund page: its worth and result, the sums behind them, its spending and each floor and agent. */
export function fundPagePart(v: FundPageView, asOf: string | null): ContextPart {
  const row = (r: Row, name: string) => num(`${name} profit or loss`, r.pnl, null, 'USD', 'forward_paper', 'pnl');
  return {
    as_of: asOf,
    numbers: [
      ...v.sums.filter((s) => s.num !== null).map((s) =>
        num(s.label, s.value, s.num, 'USD', s.glossary === 'costs' ? 'real' : s.glossary === 'live_pnl' ? 'estimate' : 'forward_paper', s.glossary || null)),
      ...(v.spending?.lines.length ? [num('Spending a month', v.spending.monthly, null, 'USD', 'real' as const, 'costs')] : []),
      ...v.floors.flatMap((f) => [row(f, f.name), ...f.agents.map((a) => row(a, `${f.name} ${a.name}`))]),
    ],
    entities: v.floors.flatMap((f) => [floorEntity(f.id, f.name), ...f.agents.map((a) => traderEntity(a.id, `${f.name} ${a.name}`))]),
    notes: [`${v.result}, ${v.worthAt}.`, ...(v.early ? [v.early] : []), ...v.checks.map((c) => `${c.label}: ${c.text}`), v.lab],
    links: [
      { label: 'Full report', href: '/details' },
      { label: 'Settings', href: '/ceo/settings' },
    ],
  };
}

/** The floors compared: its tiles, each floor and the top strategies. */
export function fundPart(f: Fund): ContextPart {
  return {
    as_of: f.as_of,
    numbers: tileNumbers(fundTiles(f)),
    entities: [...rankFloors(f.floors).map((x) => floorEntity(x.id, x.name)), ...f.top_strategies.map((s) => strategyEntity(s.id, s.name))],
    links: [
      ...f.floors.map((x) => ({ label: x.name, href: `/floors/${encodeURIComponent(x.id)}` })),
      { label: 'Strategies', href: '/strategies' },
    ],
  };
}

export function floorDetailPart(f: FloorDetail): ContextPart {
  return {
    title: f.name,
    numbers: tileNumbers(floorTiles(f)),
    entities: [floorEntity(f.id, f.name), ...f.traders_list.map((t) => traderEntity(t.id, t.name)), ...f.leaderboard.map((s) => strategyEntity(s.id, s.name))],
    links: [{ label: `${f.name} strategies`, href: `/strategies?floor=${encodeURIComponent(f.id)}` }],
    notes: [f.description, `Capital split: ${f.supervisor.rule}`].filter(Boolean),
  };
}

/** What a floor holds and risks, as its first panel says it. */
export function floorRiskPart(r: FloorRisk): ContextPart {
  return {
    as_of: r.as_of,
    numbers: tileNumbers(riskTiles(r)),
    entities: r.positions.filter((p) => p.strategy_id).map((p) => strategyEntity(p.strategy_id, p.strategy_name)),
    notes: [r.summary, r.hedging, ...r.remaining, ...r.controls],
  };
}

/** What each trader decided about its risk, and why. */
export function riskCallsPart(r: FloorRiskCalls): ContextPart {
  return {
    entities: r.traders.map((c) => traderEntity(c.trader_id, c.trader_name)),
    notes: [r.summary, ...callRows(r.traders).map((c) => `${c.trader}: ${c.decision}. ${c.reason}`), ...r.rules],
  };
}

/** A strategy: its forward tiles, and the backtest figures labelled as backtest. */
export function strategyPart(s: Strategy): ContextPart {
  const b = s.backtest;
  return {
    title: s.name,
    numbers: [
      ...tileNumbers(strategyTiles(s)),
      num('Backtest Sharpe', sharpe(b.sharpe), b.sharpe, null, 'backtest', 'sharpe'),
      num('Backtest return', pctPoints(b.return_pct), b.return_pct, '%', 'backtest'),
    ],
    entities: [strategyEntity(s.id, s.name), floorEntity(s.floor), ...s.held_by.map((t) => traderEntity(t.id, t.name))],
    notes: ['The backtest is the frozen test-window result; it is never used to rank.'],
  };
}

export function traderPart(t: Trader): ContextPart {
  return {
    title: t.name,
    numbers: tileNumbers(traderTiles(t)),
    entities: [traderEntity(t.id, t.name), floorEntity(t.floor), ...t.holdings.map((h) => strategyEntity(h.strategy_id, h.strategy_name))],
    notes: [t.style_description].filter(Boolean),
  };
}

/** The strategies leaderboard as listed: rank and forward return of each. */
export function leaderboardPart(l: Leaderboard): ContextPart {
  const numbers: PageNumber[] = [];
  for (const s of l.strategies) {
    const r = leaderboardRow(s, l.min_days);
    numbers.push(num(`${s.name} forward return`, r.ret, s.forward.return_pct, '%', 'forward_paper', 'forward_return'));
  }
  return {
    numbers,
    entities: l.strategies.map((s) => strategyEntity(s.id, s.name)),
    notes: [`Ranked on ${l.ranked_on}. A strategy is ranked after ${l.min_days} forward days.`],
  };
}

/** The seed trials: the KPI row and each trial. */
export function seedTrialsPart(trials: Trial[], status: Status | null): ContextPart {
  return {
    as_of: status?.data_as_of ?? null,
    numbers: kpiNumbers(kpis(trials, status), 'forward_paper'),
    entities: trials.map(trialEntity),
  };
}

/** The trials table: each trial's return and P&L as shown. */
export function trialsPart(trials: Trial[]): ContextPart {
  return {
    numbers: trials.flatMap((t) => {
      const r = trialListRow(t);
      return [num(`${t.name} return`, r.ret, null, '%', 'forward_paper'), num(`${t.name} P&L`, r.pnl, null, 'USD', 'forward_paper')];
    }),
    entities: trials.map(trialEntity),
  };
}

/** The risk page's KPI row and each trial. */
export function riskPart(trials: Trial[]): ContextPart {
  return { numbers: kpiNumbers(riskKpis(trials), 'forward_paper'), entities: trials.map(trialEntity) };
}

/** One trial: its KPI row. */
export function trialPart(t: Trial): ContextPart {
  return {
    title: t.name,
    numbers: kpiNumbers(trialKpis(t), 'forward_paper'),
    entities: [trialEntity(t)],
    notes: [t.estimated ? 'Some marks use estimated funding.' : '', t.caveat ?? ''].filter(Boolean),
  };
}

/** What a page shows instead of data. */
export function unavailablePart(m: { title: string; text: string }): ContextPart {
  return { notes: [`No data shown: ${m.title}. ${m.text}`] };
}
