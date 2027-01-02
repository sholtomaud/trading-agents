/**
 * Which glossary entry each label on the pages means (issue #10). The definition bubble
 * (glossary-tip) looks up any column header, tile label or fact label that has no `data-glossary`
 * of its own here, so every indicator on every page explains itself on hover without each page
 * wiring it up. server/tests/test_glossary_client.py checks every key below has an entry.
 *
 * Labels are matched case-insensitively on their own text (a header's first text node), with
 * whitespace collapsed. Labels that are not indicators (a date, a name column) are in PLAIN.
 */
export const LABEL_KEYS: Record<string, string> = {
  // -- the CEO's headline and treasury
  'Runway': 'runway',
  'Median runway': 'runway',
  'Net cash flow': 'net_cash_flow',
  'Net cash flow, 30 days': 'net_cash_flow',
  'Drawdown against the limit': 'drawdown',
  'Return after costs vs benchmark': 'return_vs_benchmark',
  'Directive compliance': 'directives',
  'Chance of closing within 12 months': 'p_close_12m',
  'Horizon': 'forecast_horizon',
  'Prior': 'forecast_prior',
  'Evidence': 'forecast_evidence',
  'Seed': 'forecast_seed',
  'Run at': 'forecast_run',
  'NAV': 'nav',
  'Liquid': 'liquid',
  'Reserve required': 'reserve',
  'Reserve coverage': 'reserve_coverage',
  'Trading income': 'trading_income',
  'Costs': 'costs',
  'Cost': 'costs',
  'Monthly': 'costs',
  'Last 30 days': 'costs',
  'Cost ratio': 'cost_ratio',
  'Break-even return': 'breakeven_return',

  // -- the fund, floors, strategies and traders
  'Fund equity': 'equity',
  'Equity now': 'equity',
  'Floor equity': 'equity',
  'Equity (mark)': 'equity',
  'Capital': 'capital',
  'Share': 'capital_share',
  'Share of floor': 'capital_share',
  'Forward return': 'forward_return',
  'Return': 'forward_return',
  'Forward Sharpe': 'sharpe',
  'Sharpe': 'sharpe',
  'Max drawdown': 'max_drawdown',
  'Max DD': 'max_drawdown',
  'Deepest drawdown': 'max_drawdown',
  'Current drawdown': 'current_drawdown',
  'vs buy & hold': 'vs_benchmark',
  'vs BTC': 'vs_benchmark',
  'BTC buy-and-hold': 'benchmark',
  'Buy-and-hold': 'benchmark',
  'Forward paper · decides rank': 'forward_paper',
  'Forward paper': 'forward_paper',
  'Backtest · never ranks': 'backtest',
  'Backtest': 'backtest',
  'Deflated': 'deflated_sharpe',
  'Deflated Sharpe': 'deflated_sharpe',
  'Variants tried': 'trials',
  'Trials': 'trials',
  'Days': 'forward_days',
  'Forward days': 'forward_days',
  'Forward start': 'forward_start',
  'Frozen on': 'frozen_on',
  'Code hash': 'code_hash',
  'Parameters': 'parameters',
  'Configuration': 'parameters',
  'Symbols': 'symbols',
  'Rank': 'rank',
  '#': 'rank',
  'Status': 'strategy_status',
  'Strategy': 'strategy',
  'Strategies': 'strategy',
  'Family': 'family',
  'Source': 'source',
  'Discovered by': 'discovered_by',
  'Floor': 'floor',
  'Trader': 'trader',
  'Traders': 'traders_holding',
  'Style': 'trader_style',
  'Holdings': 'holdings',
  'New weights': 'holdings',
  'Last rebalance': 'rebalance',
  'Next rebalance': 'rebalance',
  'Why': 'rebalance',
  'Rule': 'supervisor_rule',
  'Last 60 days': 'sparkline',
  'Setting': 'gate',
  'Bounds': 'tuning_bounds',
  'Set by': 'tuning_bounds',
  'Leaderboard': 'leaderboard',

  // -- positions, exposure and risk
  'Exposure': 'gross_exposure',
  'Gross exposure': 'gross_exposure',
  'Net exposure': 'net_exposure',
  'Open notional': 'gross_exposure',
  'Notional': 'notional',
  'Leverage': 'leverage',
  'Unrealised P&L': 'unrealised_pnl',
  'Unrealised': 'unrealised_pnl',
  'Realised': 'realised_pnl',
  'P&L': 'pnl',
  'Paper P&L': 'pnl',
  'Fees': 'fees',
  'Fees paid': 'fees',
  'Fee': 'fees',
  'Funding': 'funding',
  'Cash': 'cash',
  'Cash in': 'cash_in',
  'Deployed': 'deployed',
  '1-day VaR (95%)': 'var',
  'Worst day': 'worst_day',
  'Price age': 'price_age',
  'Next decision': 'next_decision',
  'Last decision': 'next_decision',
  'Decides': 'cadence',
  'Paper book now': 'desk_equity',
  'Position': 'position',
  'Open paper positions': 'position',
  'State': 'agent_state',

  'In the market': 'floor_in_market',
  'Hedged': 'floor_hedged',
  'Decision': 'risk_call',
  'If every coin falls 10%': 'floor_scenario',
  'If every coin rises 10%': 'floor_scenario',
  'Market': 'floor_market',
  'Long': 'gross_exposure',
  'Short': 'gross_exposure',
  'Left unhedged': 'net_exposure',
  'Below its peak': 'current_drawdown',
  'Coin': 'symbols',

  // -- the seed trials
  'Engine': 'engine',
  'Trial': 'seed',
  'Trials running': 'seed',
  'Trial start': 'forward_start',
  'Days elapsed': 'forward_days',
  'Planned days': 'planned_days',
  'Data as of': 'data_freshness',
  'Trades': 'trades',

  // -- the lab
  'Agent': 'trainee',
  'Room': 'room',
  'Gen': 'generation',
  'Generation': 'generation',
  'Best train Sharpe': 'train_sharpe',
  'Train Sharpe': 'train_sharpe',
  'Best validation Sharpe': 'validation_sharpe',
  'Validation Sharpe': 'validation_sharpe',
  'Test window': 'test_window',
  'Tested': 'test_window',
  'Graduated': 'gate',
  'Learning': 'trainee',
  'Compute share': 'compute_share',
  'Archive': 'diversity_archive',
  'Last activity': 'last_activity',
  'Candidate': 'candidate',
  'Candidates': 'candidate',
  'Window': 'window',
  'Train window': 'window',
  'Validation window': 'window',
  'Validation gate': 'validation_sharpe',
  'Graduation gate': 'gate',
  'Evaluations': 'trials',
  'Stage': 'gate',
  'Trainee': 'trainee',
  'Share of its capital': 'capital_share',

  // -- simulations
  'Funds still open': 'sim_open',
  'Money you would add': 'sim_top_up',
  'Typical ending': 'sim_ending',
  'Worst ending': 'sim_ending',
  'Best ending': 'sim_ending',
  'Ended with': 'sim_ending',
  'Beat holding bitcoin': 'sim_holding',
  'Holding bitcoin': 'sim_holding',
  'Money left': 'sim_money',
  'Made by trading': 'sim_trading',
  'Costs paid': 'costs',
  'Agents training': 'trainee',
  'Training': 'trials',
  'Bitcoin (made up)': 'sim_market',
  'Money in it': 'sim_in_it',
  'Made so far': 'sim_made',
  'Average fund': 'sim_average',
  'Bad luck': 'sim_luck',
  'Good luck': 'sim_luck',
  'Made money in': 'sim_average',
  'Strategies tried': 'trials',
  'Best score': 'validation_sharpe',
};

/** Labels that name a row or a column of names, not an indicator: no bubble. */
export const PLAIN = new Set(
  ['Date', 'Value', 'Kind', 'Side', 'Entry', 'Exit', 'Bar', 'Strategy name', 'Name', 'Issued', 'Expires',
    'Scope', 'Type', 'Reason', 'Time', 'Message', 'Event', 'Dates', 'Opened', 'Opening price', 'Last close',
    // simulations
    'Run', 'Batch', 'Simulation', 'Invested', 'Started', 'How it went', 'Closed', 'Size', 'Made',
    // the briefing's headings: questions, not indicators
    'Where the money is', 'Last decision', 'Why it is quiet', 'How it is doing', 'How fresh this is',
    // the owner's money questions: questions, not indicators
    'What did the fund start with?', 'What is it worth now?', 'Do you need to put more money in?',
    'Can the fund pay your salary?', 'Is it trading right now?',
    // the Fund page's sums and checks
    'Started with', 'You added', 'You took out', 'Trading', 'Needs you',
    // tonight's checks: plain names, each explained in its own line
    'Where it runs', 'Prices', 'Loss limit', 'Money', 'Alerts', 'Strategies'].map((s) => s.toLowerCase())
);

const INDEX = new Map(Object.entries(LABEL_KEYS).map(([label, key]) => [norm(label), key]));

function norm(label: string): string {
  return label.replace(/\s+/g, ' ').trim().toLowerCase();
}

/** The glossary key for a label as shown on a page, or null. */
export function keyForLabel(label: string): string | null {
  return INDEX.get(norm(label)) ?? null;
}

/** True for labels that need no definition: names, dates, raw parameter names such as `splits.train`. */
export function isPlainLabel(label: string): boolean {
  const n = norm(label);
  return n === '' || PLAIN.has(n) || /^[a-z0-9_.]+$/.test(label.trim());
}

/** The part of an element annotate() touches (a header, tile label or fact label). */
export interface LabelElement {
  dataset: DOMStringMap;
  firstChild: { nodeType: number; textContent: string | null } | null;
  textContent: string | null;
  hasAttribute(name: string): boolean;
  setAttribute(name: string, value: string): void;
}

/** A label's own text: its first text node when it has one (a header with a sort arrow), else all of it. */
export function labelText(el: LabelElement): string {
  const first = el.firstChild;
  const own = first && first.nodeType === 3 ? (first.textContent ?? '') : '';
  return (own.trim() ? own : (el.textContent ?? '')).replace(/\s+/g, ' ').trim();
}

/**
 * Gives each label with a known meaning `data-glossary` and keyboard focus, so the definition
 * bubble shows on hover and focus. Leaves labels that already name a key alone. Returns the labels
 * that are neither known nor plain, for a test to report.
 */
export function annotate(els: Iterable<LabelElement>): string[] {
  const missing: string[] = [];
  for (const el of els) {
    if (el.dataset.glossary) continue;
    const text = labelText(el);
    const key = keyForLabel(text);
    if (key) {
      el.dataset.glossary = key;
      if (!el.hasAttribute('tabindex')) el.setAttribute('tabindex', '0');
    } else if (!isPlainLabel(text)) {
      missing.push(text);
    }
  }
  return missing;
}

/** Where labels are: column headers, tile and KPI labels, and fact names, inside the page. */
export const LABEL_SELECTOR = 'main th, main .label, main dt';
