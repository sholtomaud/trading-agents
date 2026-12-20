/**
 * The drill-down map's tree (docs/ceo-plan.md, "The drill-down map"): pure, built from what the API
 * returns, with no DOM. The renderer (map-page) lays it out with `layoutMap` and draws it as
 * positioned HTML; a canvas renderer could draw the same tree later.
 *
 * Health of strategies, traders and floors (`health`) uses the server's rules, not new thresholds:
 * - The strategy status the server computes (server/trading_agents/fund.py) decides first:
 *   probation and retired are red, warming_up is grey.
 * - Drawdown past its limit is red ("breached"); over half of it is orange. The limits are the
 *   server's [risk] max_trial_drawdown (strategies) and max_floor_drawdown (floors and the traders'
 *   sleeves of a floor), served in /api/floor `limits`. "Half" is the headline's default
 *   drawdown_warn (0.5, server/trading_agents/ceo/headline.py), which the API does not serve.
 * - Trailing buy-and-hold (forward vs_benchmark_pct below zero) is orange, as the headline's
 *   return_vs_benchmark indicator is warn below zero.
 * - Without a server status (traders, floors), fewer forward days than the leaderboard's min_days
 *   is warming up (grey), as fund.py warms up strategies.
 * - Current drawdown is the fall from the peak of the `spark`, the last forward equity points the
 *   API serves; with no spark it falls back to the forward max_drawdown.
 */
import type {
  Directive,
  DirectiveState,
  FloorDetail,
  FloorSummary,
  Fund,
  Headline,
  Indicator,
  RiskLimits,
  RunwayHistory,
  StrategySummary,
  TraderSummary,
  Treasury,
} from '../../../contract/types.ts';
import { money } from './format.ts';
import { ddText, holdingsText, pctPoints, ppText, rankFloors } from './pool-view.ts';
import { pCloseText } from './runway-view.ts';

export type NodeStatus = Indicator['status'] | 'warming';
export type Health = 'green' | 'orange' | 'grey' | 'red';

export interface MapNode {
  /** Unique in the tree and stable across refreshes: the path of keys from the root. */
  id: string;
  label: string;
  value_text: string;
  /** One line under the value: why it has its status, or what it holds. */
  detail: string;
  status: NodeStatus;
  /** The word shown instead of the generic one where no status rule applies ("Real cost"). */
  status_text: string | null;
  health: Health | null;
  /** Key of its glossary entry, or null. */
  glossary: string | null;
  /** Its page. */
  href: string;
  /** Nodes of one group are kept together (a cluster kind). */
  group: string;
  /** null: a leaf, or lazy (see `lazy`); [] an empty level. */
  children: MapNode[] | null;
  /** Set when its children need another fetch: /api/floors/{floor}. */
  lazy: { floor: string } | null;
}

export interface MapData {
  headline: Headline;
  treasury: Treasury | null;
  runway: RunwayHistory | null;
  directives: DirectiveState | null;
  fund: Fund | null;
  /** Floor details fetched so far, by floor id. */
  floors: Record<string, FloorDetail>;
  /** The server's risk limits (/api/floor); null when unknown. */
  limits: RiskLimits | null;
  /** Forward days before a strategy is ranked (/api/strategies min_days). */
  minDays: number;
}

const STATUS_WORDS: Record<NodeStatus, string> = {
  ok: 'On track',
  warn: 'Watch',
  critical: 'Critical',
  unknown: 'Unknown',
  warming: 'Warming up',
};

/** The word shown beside the status colour. */
export function nodeStatusLabel(n: Pick<MapNode, 'status' | 'status_text'>): string {
  return n.status_text ?? STATUS_WORDS[n.status] ?? 'Unknown';
}

export const HEALTH_STATUS: Record<Health, NodeStatus> = { green: 'ok', orange: 'warn', red: 'critical', grey: 'warming' };

export interface HealthInput {
  /** The server's strategy status; absent for traders and floors. */
  status?: StrategySummary['status'];
  days: number;
  /** Current drawdown, a fraction; null when unknown. */
  drawdown: number | null;
  /** Forward return minus buy-and-hold, percentage points; null when unknown. */
  vsBenchmark: number | null;
}

export interface HealthRules {
  drawdownLimit: number | null;
  minDays: number;
}

/** Green, orange, grey or red, with the reason in words (see the module comment for the rules). */
export function health(x: HealthInput, rules: HealthRules): { health: Health; reason: string } {
  if (x.status === 'probation') return { health: 'red', reason: 'On probation (the server\'s rule).' };
  if (x.status === 'retired') return { health: 'red', reason: 'Retired after repeated probation.' };
  if (x.status === 'warming_up') return { health: 'grey', reason: `Warming up: fewer than ${rules.minDays} forward days.` };
  const lim = rules.drawdownLimit;
  const dd = x.drawdown;
  if (lim !== null && lim > 0 && dd !== null && dd > lim) {
    return { health: 'red', reason: `Breached: drawdown ${ddText(dd)} is past its ${ddText(lim)} limit.` };
  }
  if (x.status === undefined && x.days < rules.minDays) {
    return { health: 'grey', reason: `Warming up: ${x.days} of ${rules.minDays} forward days.` };
  }
  if (lim !== null && lim > 0 && dd !== null && dd > lim / 2) {
    return { health: 'orange', reason: `Near its limit: drawdown ${ddText(dd)} is over half of ${ddText(lim)}.` };
  }
  if (x.vsBenchmark !== null && x.vsBenchmark < 0) {
    return { health: 'orange', reason: `Trailing buy-and-hold by ${ppText(-x.vsBenchmark).slice(1)}.` };
  }
  return { health: 'green', reason: 'Active, within its limits and ahead of buy-and-hold.' };
}

/** The fall from the peak of the forward curve, a fraction; `fallback` with no curve. */
export function currentDrawdown(spark: number[], fallback: number | null): number | null {
  if (!spark.length) return fallback;
  const peak = Math.max(...spark);
  if (!(peak > 0)) return fallback;
  return Math.max(0, 1 - spark[spark.length - 1] / peak);
}

const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

function node(parent: string, key: string, over: Partial<MapNode> & Pick<MapNode, 'label' | 'value_text' | 'href'>): MapNode {
  return {
    id: `${parent}/${key}`,
    detail: '',
    status: 'unknown',
    status_text: null,
    health: null,
    glossary: null,
    group: '',
    children: null,
    lazy: null,
    ...over,
  };
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

function monthsShort(v: number): string {
  return String(Number(v.toFixed(1)));
}

function runwayChildren(id: string, d: MapData, ind: Record<string, Indicator>): MapNode[] {
  const out: MapNode[] = [];
  const t = d.treasury;
  const runwayStatus = ind.runway?.status ?? 'unknown';
  if (t) {
    out.push(
      node(id, 'net-cash-flow', {
        label: 'Net cash flow, 30 days',
        value_text: money(t.net_cash_flow_30d),
        detail: `Paper income ${money(t.income_30d)} less real costs ${money(t.costs_30d)}.`,
        status: ind.net_cash_flow?.status ?? 'unknown',
        glossary: 'net_cash_flow',
        href: '/ceo/treasury',
      })
    );
    out.push(
      node(id, 'costs', {
        label: 'Costs per month',
        value_text: money(t.costs_monthly),
        detail:
          `${plural(t.costs.length, 'cost line', 'cost lines')}` +
          (t.breakeven_return_pct === null ? '.' : `; break-even return ${t.breakeven_return_pct.toFixed(1)}% a year.`),
        status_text: 'Real cost',
        glossary: 'cost_ratio',
        href: '/ceo/treasury',
        children: t.costs.map((c) =>
          node(`${id}/costs`, slug(`${c.kind}-${c.label}`), {
            label: c.label,
            value_text: money(c.monthly),
            detail: `Per month (${c.source}); ${money(c.last_30d)} in the last 30 days.`,
            status_text: 'Real cost',
            glossary: c.kind === 'tax_provision' ? 'tax_provision' : null,
            href: '/ceo/treasury',
          })
        ),
      })
    );
  }
  const f = d.runway?.latest ?? null;
  if (!f) {
    out.push(
      node(id, 'median', {
        label: 'Median runway',
        value_text: 'Not forecast yet',
        detail: 'The nightly runway forecast has not run yet.',
        glossary: 'runway',
        href: '/ceo/runway',
      })
    );
    return out;
  }
  const h = f.horizon_months;
  const m = (v: number | null) => (v === null ? `more than ${h}` : monthsShort(v));
  out.push(
    node(id, 'median', {
      label: 'Median runway',
      value_text: f.median_months === null ? `More than ${h} months` : `${monthsShort(f.median_months)} months (${m(f.p10_months)} to ${m(f.p90_months)})`,
      detail: 'Median months until the fund cannot pay its costs, with the 80% band. Status: the runway indicator\'s.',
      status: runwayStatus,
      glossary: 'runway',
      href: '/ceo/runway',
    }),
    node(id, 'p-close', {
      label: 'Chance of closing within 12 months',
      value_text: pCloseText(f.p_close_12m),
      detail: `Share of ${f.paths.toLocaleString('en-US')} simulated paths that close within a year. Status: the runway indicator's.`,
      status: runwayStatus,
      glossary: 'p_close_12m',
      href: '/ceo/runway',
    }),
    node(id, 'evidence', {
      label: 'Evidence',
      value_text: plural(f.evidence_days, 'forward paper day', 'forward paper days'),
      detail: 'Forward paper days the forecast rests on; few days means a wide band.',
      status_text: 'Context',
      glossary: 'paper',
      href: '/ceo/runway',
    })
  );
  return out;
}

function cashChildren(id: string, t: Treasury | null): MapNode[] {
  if (!t) return [];
  return [
    node(id, 'income', {
      label: 'Income, 30 days (paper)',
      value_text: money(t.income_30d),
      detail: 'Trading income from paper trials, after full fees and funding.',
      status_text: 'Paper',
      glossary: 'paper',
      href: '/ceo/treasury',
    }),
    ...t.costs.map((c) =>
      node(id, slug(`${c.kind}-${c.label}`), {
        label: c.label,
        value_text: money(c.last_30d),
        detail: `Charged in the last 30 days (${c.source}); ${money(c.monthly)} a month expected.`,
        status_text: 'Real cost',
        glossary: c.kind === 'tax_provision' ? 'tax_provision' : null,
        href: '/ceo/treasury',
      })
    ),
  ];
}

const floorHref = (id: string) => `/floors/${encodeURIComponent(id)}`;

function drawdownChildren(id: string, d: MapData): MapNode[] {
  if (!d.fund) return [];
  const lim = d.limits?.max_floor_drawdown ?? null;
  return rankFloors(d.fund.floors).map((f) => {
    const dd = currentDrawdown(f.spark, f.forward.max_drawdown);
    const h = health({ days: f.forward.days, drawdown: dd, vsBenchmark: null }, { drawdownLimit: lim, minDays: d.minDays });
    return node(id, f.id, {
      label: f.name,
      value_text: `${ddText(dd)} below its peak` + (lim !== null ? ` (limit ${ddText(lim)})` : ''),
      detail: h.reason,
      status: HEALTH_STATUS[h.health],
      health: h.health,
      glossary: 'max_drawdown',
      href: floorHref(f.id),
    });
  });
}

const CLUSTERS: { health: Health; strategies: string; traders: string }[] = [
  { health: 'red', strategies: 'Strategies on probation, retired or breached', traders: 'Traders past a limit' },
  { health: 'orange', strategies: 'Strategies near a limit', traders: 'Traders near a limit' },
  { health: 'green', strategies: 'Strategies doing well', traders: 'Traders doing well' },
  { health: 'grey', strategies: 'Strategies warming up', traders: 'Traders warming up' },
];

function strategyHealth(s: StrategySummary, d: MapData) {
  return health(
    { status: s.status, days: s.forward.days, drawdown: currentDrawdown(s.spark, s.forward.max_drawdown), vsBenchmark: s.forward.vs_benchmark_pct },
    { drawdownLimit: d.limits?.max_trial_drawdown ?? null, minDays: d.minDays }
  );
}

function traderHealth(t: TraderSummary, d: MapData) {
  return health(
    { days: t.forward.days, drawdown: currentDrawdown(t.spark, t.forward.max_drawdown), vsBenchmark: t.forward.vs_benchmark_pct },
    { drawdownLimit: d.limits?.max_floor_drawdown ?? null, minDays: d.minDays }
  );
}

function forwardText(f: StrategySummary['forward']): string {
  const vs = f.vs_benchmark_pct === null ? '' : ` · ${ppText(f.vs_benchmark_pct)} vs buy-and-hold`;
  return `${pctPoints(f.return_pct)}${vs}`;
}

function strategyNode(parent: string, s: StrategySummary, d: MapData): MapNode {
  const h = strategyHealth(s, d);
  const sharpe = s.forward.sharpe === null ? 'Sharpe not yet' : `Sharpe ${s.forward.sharpe.toFixed(2)}`;
  return node(parent, s.id, {
    label: s.name,
    value_text: forwardText(s.forward),
    detail: `${s.forward.days} forward days · ${sharpe} · max drawdown ${ddText(s.forward.max_drawdown)}. ${h.reason}`,
    status: HEALTH_STATUS[h.health],
    health: h.health,
    href: `/strategies/${encodeURIComponent(s.id)}`,
  });
}

function traderNode(parent: string, t: TraderSummary, d: MapData, byId: Map<string, StrategySummary>): MapNode {
  const h = traderHealth(t, d);
  const id = `${parent}/${t.id}`;
  return node(parent, t.id, {
    label: t.name,
    value_text: forwardText(t.forward),
    detail: `Holds ${holdingsText(t.holdings)}. ${h.reason}`,
    status: HEALTH_STATUS[h.health],
    health: h.health,
    href: `/traders/${encodeURIComponent(t.id)}`,
    children: t.holdings.length
      ? t.holdings.map((x) => {
          const s = byId.get(x.strategy_id);
          const sh = s ? strategyHealth(s, d) : null;
          return node(id, x.strategy_id, {
            label: x.strategy_name,
            value_text: `${(x.weight * 100).toFixed(1)}% of the trader`,
            detail: s ? `${forwardText(s.forward)}. ${sh!.reason}` : 'Not on the floor\'s leaderboard.',
            status: sh ? HEALTH_STATUS[sh.health] : 'unknown',
            health: sh?.health ?? null,
            href: `/strategies/${encodeURIComponent(x.strategy_id)}`,
          });
        })
      : null,
  });
}

function floorClusters(id: string, fd: FloorDetail, d: MapData): MapNode[] {
  const byId = new Map(fd.leaderboard.map((s) => [s.id, s]));
  const strat = fd.leaderboard.map((s) => ({ s, h: strategyHealth(s, d).health }));
  const trad = fd.traders_list.map((t) => ({ t, h: traderHealth(t, d).health }));
  const out: MapNode[] = [];
  for (const kind of ['strategies', 'traders'] as const) {
    for (const c of CLUSTERS) {
      const key = `${kind}-${c.health}`;
      const cid = `${id}/${key}`;
      const children =
        kind === 'strategies'
          ? strat.filter((x) => x.h === c.health).map((x) => strategyNode(cid, x.s, d))
          : trad.filter((x) => x.h === c.health).map((x) => traderNode(cid, x.t, d, byId));
      if (!children.length) continue;
      out.push(
        node(id, key, {
          label: c[kind],
          value_text: kind === 'strategies' ? plural(children.length, 'strategy', 'strategies') : plural(children.length, 'trader', 'traders'),
          detail: children.map((n) => n.label).join(', '),
          status: HEALTH_STATUS[c.health],
          health: c.health,
          href: kind === 'strategies' ? `/strategies?floor=${encodeURIComponent(fd.id)}` : floorHref(fd.id),
          group: kind,
          children,
        })
      );
    }
  }
  return out;
}

function returnChildren(id: string, d: MapData): MapNode[] {
  if (!d.fund) return [];
  return rankFloors(d.fund.floors).map((f: FloorSummary) => {
    const h = health(
      { days: f.forward.days, drawdown: currentDrawdown(f.spark, f.forward.max_drawdown), vsBenchmark: f.forward.vs_benchmark_pct },
      { drawdownLimit: d.limits?.max_floor_drawdown ?? null, minDays: d.minDays }
    );
    const fd = d.floors[f.id];
    const fid = `${id}/${f.id}`;
    return node(id, f.id, {
      label: f.name,
      value_text: forwardText(f.forward),
      detail: `${f.forward.days} forward days, ${f.active_strategies} of ${f.strategies} strategies active, ${plural(f.traders, 'trader', 'traders')}. ${h.reason}`,
      status: HEALTH_STATUS[h.health],
      health: h.health,
      glossary: 'benchmark',
      href: floorHref(f.id),
      children: fd ? floorClusters(fid, fd, d) : null,
      lazy: fd ? null : { floor: f.id },
    });
  });
}

const typeLabel = (t: Directive['type']) => {
  const s = t.replace(/_/g, ' ');
  return s.charAt(0).toUpperCase() + s.slice(1);
};

function directiveChildren(id: string, s: DirectiveState | null): MapNode[] {
  if (!s) return [];
  const open = s.breaches.filter((b) => b.cleared_at === null);
  const type = new Map(s.directives.map((x) => [x.id, x.type]));
  // As the headline: a breached solvency directive is critical, any other breach a warning.
  const level = (directiveId: number): NodeStatus => (type.get(directiveId) === 'solvency' ? 'critical' : 'warn');
  const out: MapNode[] = open.map((b) =>
    node(id, `breach-${b.id}`, {
      label: `Breach: ${b.message}`,
      value_text: `Since ${b.ts.slice(0, 10)} ${b.ts.slice(11, 16)} UTC`,
      detail: b.message,
      status: level(b.directive_id),
      glossary: 'directive',
      href: '/ceo/directives',
    })
  );
  for (const x of s.directives.filter((x) => x.active)) {
    const breached = open.some((b) => b.directive_id === x.id);
    out.push(
      node(id, `directive-${x.id}`, {
        label: typeLabel(x.type),
        value_text: x.summary,
        detail: `“${x.reason}”` + (x.enforced ? (breached ? ' Breached now.' : ' Being met.') : ' A note: shown, not enforced.'),
        status: !x.enforced ? 'unknown' : breached ? level(x.id) : 'ok',
        status_text: x.enforced ? null : 'Not enforced',
        glossary: 'directive',
        href: '/ceo/directives',
      })
    );
  }
  return out;
}

/** The whole tree from what the API returned. Floor details not yet fetched are lazy. */
export function buildMap(d: MapData): MapNode {
  const ind: Record<string, Indicator> = Object.fromEntries(d.headline.indicators.map((i) => [i.key, i]));
  const root = node('', 'map', { label: 'The fund', value_text: '', href: '/ceo', children: [] });
  root.id = 'map';
  root.children = d.headline.indicators.map((i) => {
    const id = `map/${i.key}`;
    const children =
      i.key === 'runway'
        ? runwayChildren(id, d, ind)
        : i.key === 'net_cash_flow'
          ? cashChildren(id, d.treasury)
          : i.key === 'drawdown'
            ? drawdownChildren(id, d)
            : i.key === 'return_vs_benchmark'
              ? returnChildren(id, d)
              : directiveChildren(id, d.directives);
    return node('map', i.key, {
      label: i.label,
      value_text: i.value_text.trim() || 'unknown',
      detail: i.detail,
      status: i.status,
      glossary: i.glossary || null,
      href: i.link,
      group: 'indicators',
      children,
    });
  });
  return root;
}

/** The expanded path after a click on `id` at `level`: opens it there, or folds it if open. */
export function toggle(path: string[], level: number, id: string): string[] {
  if (path[level] === id) return path.slice(0, level);
  return [...path.slice(0, level), id];
}

export interface VisibleLevel {
  parent: MapNode | null;
  nodes: MapNode[];
}

/**
 * The levels on screen for an expanded path. Ids no longer in the tree, and leaves, drop off the
 * path; a lazy node stays on it with `pending` set so the page fetches its children.
 */
export function visibleLevels(root: MapNode, path: string[]): { path: string[]; levels: VisibleLevel[]; pending: { floor: string } | null } {
  const levels: VisibleLevel[] = [{ parent: null, nodes: root.children ?? [] }];
  const kept: string[] = [];
  let pending: { floor: string } | null = null;
  for (const id of path) {
    const n = levels[levels.length - 1].nodes.find((x) => x.id === id);
    if (!n) break;
    if (n.children === null) {
      if (n.lazy) {
        kept.push(id);
        pending = n.lazy;
      }
      break;
    }
    kept.push(id);
    levels.push({ parent: n, nodes: n.children });
  }
  return { path: kept, levels, pending };
}

/** Every node of the tree, depth first: for lookups by id. */
export function findNode(root: MapNode, id: string): MapNode | null {
  if (root.id === id) return root;
  for (const c of root.children ?? []) {
    const f = findNode(c, id);
    if (f) return f;
  }
  return null;
}

/** The heading above a level of the map. */
export function levelTitle(parent: Pick<MapNode, 'label'> | null): string {
  return parent ? `Inside ${parent.label}` : 'The five headline numbers';
}

export type PendingState = 'loading' | 'starting' | 'missing' | 'offline';

/** What a lazy node's level shows while its floor is fetched, or when it cannot be. */
export function pendingNote(label: string, state: PendingState): string {
  if (state === 'loading') return `Loading ${label}…`;
  if (state === 'starting') return `${label}: the strategy pool is not ready yet. This fills in by itself when it is.`;
  if (state === 'missing') return `${label}: no such floor on this server (HTTP 404).`;
  return `${label}: the server could not be reached. Retrying…`;
}

/** `As of 2026-12-15 06:30 UTC` from an ISO time, the date alone for a date. */
export function asOfText(asOf: string | null): string {
  if (!asOf) return 'As of: unknown (no complete day yet)';
  return asOf.length > 10 ? `As of ${asOf.slice(0, 10)} ${asOf.slice(11, 16)} UTC` : `As of ${asOf}`;
}
