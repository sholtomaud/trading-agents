/**
 * The summary tiles of the pool, treasury and runway pages as display values plus the number
 * behind each. The pages render these, and the page context (page-context.ts) is built from the
 * same objects, so what an assistant reads is what the page shows.
 */
import type { FloorDetail, Fund, PageNumber, RunwayForecast, Strategy, Trader, Treasury } from '../../../contract/types.ts';
import { money, trend } from './format.ts';
import { MIN_DAYS_DEFAULT, ddText, floorLabel, forwardDaysText, pctPoints, ppText, shareText } from './pool-view.ts';
import { runwaySummary } from './runway-view.ts';
import { breakevenText, costRatioText } from './treasury-view.ts';
import { sharpe } from './trainees-view.ts';
import { sharpeTile } from './briefing-view.ts';

export interface TileView {
  label: string;
  /** As the page shows it. */
  value: string;
  sub: string;
  tone?: string;
  glossary?: string;
  /** The number behind `value`, null when unknown. */
  num: number | null;
  unit: string | null;
  kind: PageNumber['kind'];
}

const tone = (v: number | null) => trend(v, 0.005);
const P = 'forward_paper' as const;

export function fundTiles(f: Fund): TileView[] {
  const ret = f.forward.return_pct;
  const sh = sharpeTile(f.forward.sharpe, f.forward.days, f.judge_days);
  return [
    { label: 'Fund equity', value: money(f.equity_now), sub: `on ${money(f.capital)} paper capital`, glossary: 'equity', num: f.equity_now, unit: 'USD', kind: P },
    { label: 'Forward return', value: pctPoints(ret), sub: f.as_of ? `to the close of ${f.as_of.slice(0, 10)}` : 'no complete day yet', tone: tone(ret), glossary: 'forward_return', num: ret, unit: '%', kind: P },
    { label: 'Forward Sharpe', value: sh.value, sub: sh.sub, glossary: 'sharpe', num: sh.early ? null : f.forward.sharpe, unit: null, kind: P },
    { label: 'Max drawdown', value: ddText(f.forward.max_drawdown), sub: 'largest fall from a peak', glossary: 'max_drawdown', num: f.forward.max_drawdown, unit: 'fraction', kind: P },
    { label: 'vs buy & hold', value: ppText(f.forward.vs_benchmark_pct), sub: 'same days, same costs', tone: tone(f.forward.vs_benchmark_pct), glossary: 'vs_benchmark', num: f.forward.vs_benchmark_pct, unit: 'pp', kind: P },
  ];
}

export function floorTiles(f: FloorDetail): TileView[] {
  const ret = f.forward.return_pct;
  return [
    { label: 'Equity now', value: money(f.equity_now), sub: `on ${money(f.capital)} paper capital`, num: f.equity_now, unit: 'USD', kind: P, glossary: 'equity' },
    { label: 'Forward return', value: pctPoints(ret), sub: `${f.forward.days} forward days`, tone: tone(ret), num: ret, unit: '%', kind: P, glossary: 'forward_return' },
    { label: 'Sharpe', value: sharpe(f.forward.sharpe), sub: 'forward, annualised', num: f.forward.sharpe, unit: null, kind: P, glossary: 'sharpe' },
    { label: 'Max drawdown', value: ddText(f.forward.max_drawdown), sub: 'largest fall from a peak', num: f.forward.max_drawdown, unit: 'fraction', kind: P, glossary: 'max_drawdown' },
    { label: 'vs buy & hold', value: ppText(f.forward.vs_benchmark_pct), sub: 'same days, same costs', tone: tone(f.forward.vs_benchmark_pct), num: f.forward.vs_benchmark_pct, unit: 'pp', kind: P, glossary: 'vs_benchmark' },
    { label: 'Strategies', value: `${f.active_strategies} / ${f.strategies}`, sub: 'active / in the pool', num: f.active_strategies, unit: 'strategies', kind: 'count' },
    { label: 'Traders', value: String(f.traders), sub: 'sharing the floor capital', num: f.traders, unit: 'traders', kind: 'count' },
  ];
}

export function strategyTiles(s: Strategy): TileView[] {
  const f = s.forward;
  return [
    { label: 'Rank', value: s.rank === null ? '—' : `#${s.rank}`, sub: s.rank === null ? 'unranked' : `on the ${floorLabel(s.floor)} floor`, num: s.rank, unit: null, kind: P },
    { label: 'Forward return', value: pctPoints(f.return_pct), sub: `since ${s.forward_start}`, tone: tone(f.return_pct), num: f.return_pct, unit: '%', kind: P, glossary: 'forward_return' },
    { label: 'Sharpe', value: sharpe(f.sharpe), sub: f.sharpe === null ? 'needs more forward days' : 'annualised daily', num: f.sharpe, unit: null, kind: P, glossary: 'sharpe' },
    { label: 'Max drawdown', value: ddText(f.max_drawdown), sub: 'largest fall from a peak', num: f.max_drawdown, unit: 'fraction', kind: P, glossary: 'max_drawdown' },
    { label: 'vs buy & hold', value: ppText(f.vs_benchmark_pct), sub: 'same days, same costs', tone: tone(f.vs_benchmark_pct), num: f.vs_benchmark_pct, unit: 'pp', kind: P, glossary: 'vs_benchmark' },
    { label: 'Forward days', value: forwardDaysText(s, MIN_DAYS_DEFAULT), sub: `${f.trades} trades`, num: f.days, unit: 'days', kind: 'count' },
  ];
}

export function traderTiles(t: Trader): TileView[] {
  const f = t.forward;
  return [
    { label: 'Capital', value: money(t.capital), sub: 'paper capital from the floor supervisor', num: t.capital, unit: 'USD', kind: P },
    { label: 'Share of floor', value: shareText(t.capital_share), sub: "of the floor's capital", num: t.capital_share, unit: 'fraction', kind: P },
    { label: 'Equity now', value: money(t.equity_now), sub: `${f.days} forward days`, num: t.equity_now, unit: 'USD', kind: P, glossary: 'equity' },
    { label: 'Forward return', value: pctPoints(f.return_pct), sub: 'after full costs', tone: tone(f.return_pct), num: f.return_pct, unit: '%', kind: P, glossary: 'forward_return' },
    { label: 'Sharpe', value: sharpe(f.sharpe), sub: 'forward, annualised', num: f.sharpe, unit: null, kind: P, glossary: 'sharpe' },
    { label: 'Max drawdown', value: ddText(f.max_drawdown), sub: 'largest fall from a peak', num: f.max_drawdown, unit: 'fraction', kind: P, glossary: 'max_drawdown' },
  ];
}

export interface StatView extends TileView {
  basis: 'paper' | 'real' | null;
  glossary: string;
}

export function treasuryCashStats(t: Treasury): StatView[] {
  const net = t.net_cash_flow_30d;
  return [
    { label: 'Trading income', value: money(t.income_30d, { signed: true }), sub: 'what the strategies would have earned', basis: 'paper', glossary: 'trading_income', tone: trend(t.income_30d), num: t.income_30d, unit: 'USD', kind: P },
    { label: 'Costs', value: money(t.costs_30d), sub: `${money(t.costs_monthly)} a month expected`, basis: 'real', glossary: 'costs', num: t.costs_30d, unit: 'USD', kind: 'real' },
    { label: 'Net cash flow', value: money(net, { signed: true }), sub: 'income minus every cost', basis: 'paper', glossary: 'net_cash_flow', tone: trend(net), num: net, unit: 'USD', kind: P },
    { label: 'Cost ratio', value: costRatioText(t.cost_ratio), sub: 'annual costs ÷ NAV (expense ratio)', basis: 'paper', glossary: 'cost_ratio', num: t.cost_ratio, unit: 'fraction', kind: P },
    { label: 'Break-even return', value: breakevenText(t.breakeven_return_pct), sub: 'needed to cover costs', basis: 'paper', glossary: 'breakeven_return', num: t.breakeven_return_pct, unit: '%', kind: P },
  ];
}

export function treasurySolvencyStats(t: Treasury): StatView[] {
  return [
    { label: 'NAV', value: money(t.nav), sub: 'fund equity after costs paid to date', basis: 'paper', glossary: 'nav', num: t.nav, unit: 'USD', kind: P },
    { label: 'Liquid', value: money(t.liquid), sub: 'cash plus positions exitable within a day', basis: 'paper', glossary: 'liquid', num: t.liquid, unit: 'USD', kind: P },
    { label: 'Reserve required', value: money(t.reserve_required), sub: `${t.reserve_months} months of operating costs`, basis: 'real', glossary: 'reserve', num: t.reserve_required, unit: 'USD', kind: 'real' },
  ];
}

export function runwayTiles(f: RunwayForecast): TileView[] {
  const s = runwaySummary(f);
  return [
    { label: 'Median runway', value: s.median, sub: s.band, glossary: 'runway', num: f.median_months, unit: 'months', kind: 'estimate' },
    { label: 'Chance of closing within 12 months', value: s.pClose, sub: `share of ${f.paths.toLocaleString('en-US')} simulated paths`, glossary: 'p_close_12m', num: f.p_close_12m, unit: 'fraction', kind: 'estimate' },
    { label: 'Evidence', value: `${f.evidence_days} days`, sub: 'forward paper days behind the forecast', glossary: 'forecast_evidence', num: f.evidence_days, unit: 'days', kind: 'count' },
  ];
}
