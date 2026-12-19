"""The glossary: every headline indicator and standard measure the app shows, defined once, with its formula
and unit (docs/ceo-plan.md, work package 24). Served by GET /api/glossary; the pages' hover bubbles and the
assistant read the same entries.

Returns are daily simple returns r_t = V_t / V_{t-1} - 1 of daily marks after full costs; annualised
figures use 365 days (crypto trades every day), as the vendored engines' reports do.
"""
from __future__ import annotations


def _e(key, term, definition, formula=None, unit=None):
    return dict(key=key, term=term, definition=definition, formula=formula, unit=unit)


ENTRIES = [
    # -- the five headline indicators
    _e('runway', 'Runway',
       'Months until the fund can no longer cover its costs, from the Bayesian forecast: the median of the simulated '
       'paths, with the 10th and 90th percentiles as an 80% band. A path closes on the first simulated day its NAV '
       'falls below [ceo] close_reserve_months months of operating costs (hosting, salary, tokens, compute, other), '
       'or reaches 0. A path that survives the whole horizon has no close time, so the runway can read "beyond 24 '
       'months". Trading income is paper: this answers "if paper results were real and continued as the evidence '
       'suggests, how long until the fund cannot pay its bills?". Unknown while [costs] are unset.',
       'median over paths of (first day d with NAV_d < close_reserve_months x monthly costs, or NAV_d <= 0) / 30.4375',
       'months'),
    _e('net_cash_flow', 'Net cash flow (30 days)',
       'Trading income (paper) minus every cost (real or configured) over the last 30 days to the latest mark. '
       'Warns when negative; critical when negative for [ceo] negative_cash_flow_months 30-day periods running.',
       'sum over the last 30 days of (income_d - costs_d)', 'USD'),
    _e('drawdown', 'Drawdown against the limit',
       'How far NAV (after costs) has fallen from its high-water mark, as a share of the allowed maximum: [risk] '
       'max_floor_drawdown, tightened by a fund-wide max_drawdown directive. Over 50% of the limit warns; over 80% '
       'is critical.', '(1 - NAV / high-water mark) / drawdown limit', 'share of the limit'),
    _e('return_vs_benchmark', 'Return after costs vs benchmark',
       'The fund\'s return on NAV after every cost over the trailing window ([ceo] benchmark_days, or since inception '
       'when shorter), minus buy-and-hold BTC over the same days. Below zero warns: the fund is trailing a passive '
       'holding.', '(NAV_end / NAV_start - 1) - (BTC_end / BTC_start - 1)', 'percentage points'),
    _e('directives', 'Directive compliance',
       'Directives in force and how many are breached now. A solvency breach is critical; any other breach warns. '
       'Notes are shown but not enforced.', 'count of open breaches', 'breaches'),
    # -- performance
    _e('nav', 'NAV (net asset value)',
       'What the fund is worth: its paper equity (the floors\' traders\' sleeves, marked at the daily close after '
       'full fees and funding) minus every cost charged so far.', 'paper equity - cumulative costs', 'USD'),
    _e('high_water_mark', 'High-water mark', 'The highest NAV the fund has reached so far.', 'max over s <= t of NAV_s',
       'USD'),
    _e('mtd_return', 'Month-to-date return', 'Return on NAV since the last mark of the previous calendar month.',
       'NAV_t / NAV_(end of last month) - 1', 'percent'),
    _e('qtd_return', 'Quarter-to-date return', 'Return on NAV since the last mark of the previous calendar quarter.',
       'NAV_t / NAV_(end of last quarter) - 1', 'percent'),
    _e('ytd_return', 'Year-to-date return', 'Return on NAV since the last mark of the previous calendar year.',
       'NAV_t / NAV_(end of last year) - 1', 'percent'),
    _e('since_inception_return', 'Since-inception return', 'Return on NAV since the fund\'s first mark.',
       'NAV_t / NAV_0 - 1', 'percent'),
    _e('volatility', 'Annualised volatility', 'The standard deviation of daily returns, scaled to a year.',
       'std(r) x sqrt(365)', 'percent a year'),
    _e('sharpe', 'Sharpe ratio',
       'Return per unit of risk: the mean daily return over its standard deviation, annualised. No risk-free rate is '
       'subtracted. Shown only with at least [strategies] min_days days of returns.', 'mean(r) / std(r) x sqrt(365)',
       'ratio'),
    _e('sortino', 'Sortino ratio', 'Like Sharpe, but only falls count as risk: the mean daily return over the downside '
       'deviation, annualised.', 'mean(r) / sqrt(mean(min(r, 0)^2)) x sqrt(365)', 'ratio'),
    _e('calmar', 'Calmar ratio', 'Annualised return over the maximum drawdown in the same period.',
       'annualised return / max drawdown', 'ratio'),
    _e('max_drawdown', 'Maximum drawdown', 'The largest fall from a peak to a later trough of the equity curve.',
       'max over t of (1 - V_t / max over s <= t of V_s)', 'percent'),
    _e('drawdown_duration', 'Drawdown duration', 'Days since the last high-water mark (current), or the longest '
       'stretch below a previous peak (maximum).', 'days from a peak until it is regained', 'days'),
    _e('beta', 'Beta to BTC', 'How much the fund moves with BTC: the slope of its daily returns on BTC\'s.',
       'cov(r, r_BTC) / var(r_BTC)', 'ratio'),
    _e('correlation_btc', 'Correlation to BTC', 'The correlation of the fund\'s daily returns with BTC\'s, from -1 to 1.',
       'corr(r, r_BTC)', 'ratio'),
    _e('hit_rate', 'Hit rate', 'The share of closed trades that made money after fees.',
       'winning trades / closed trades', 'percent'),
    _e('profit_factor', 'Profit factor', 'Gross profit of winning trades over gross loss of losing trades, after fees.',
       'sum of wins / |sum of losses|', 'ratio'),
    _e('benchmark', 'Benchmark (buy-and-hold)', 'Holding the traded asset (BTC for the fund) with the same capital and '
       'costs, doing nothing else. A strategy that trails it adds nothing a passive holding would not.', None, 'USD'),
    # -- risk
    _e('gross_exposure', 'Gross exposure', 'The sum of the absolute values of every position, longs and shorts.',
       'sum |position notional|', 'USD'),
    _e('net_exposure', 'Net exposure', 'Longs minus shorts: the fund\'s directional bet on the market.',
       'sum long notional - sum short notional', 'USD'),
    _e('leverage', 'Gross leverage', 'Gross exposure as a multiple of equity. [risk] max_gross_leverage is its limit; a '
       'max_gross_leverage directive can tighten it.', 'gross exposure / equity', 'x'),
    _e('var', 'Value at risk (VaR)', 'The daily loss not exceeded on 95% (or 99%) of days, from the history of daily '
       'returns (historical VaR).', '-quantile_5%(r) x NAV', 'USD'),
    _e('cvar', 'Conditional VaR (expected shortfall)', 'The average daily loss on the worst 5% (or 1%) of days.',
       '-mean(r | r <= quantile_5%(r)) x NAV', 'USD'),
    _e('concentration', 'Concentration (largest position)', 'The largest single position as a share of gross exposure.',
       'max |position| / gross exposure', 'percent'),
    _e('hhi', 'Herfindahl-Hirschman index (HHI)', 'How concentrated the book is: the sum of squared position weights, '
       'from 1/N (evenly spread) to 1 (one position).', 'sum w_i^2, w_i = |position_i| / gross exposure', 'ratio'),
    _e('liquidity', 'Liquidity (days to exit)', 'Days needed to close a position trading at most a set share of the '
       'symbol\'s daily volume.', '|position| / (share x average daily volume)', 'days'),
    # -- treasury
    _e('cost_ratio', 'Cost ratio', 'Annual costs as a share of NAV: the fund\'s expense-ratio equivalent.',
       'costs per month x 12 / NAV', 'share a year'),
    _e('breakeven_return', 'Break-even return', 'The annual return on NAV needed for income to pay the operating costs '
       'after the tax provision.', 'operating costs per month x 12 / (NAV x (1 - tax provision rate))',
       'percent a year'),
    _e('cash_flow', 'Cash flow', 'Each day: trading income (the change in paper equity) minus costs charged that day '
       '(fixed costs at monthly / 30.4375, metered tokens and compute, and the change in the tax provision).',
       'income_d - costs_d', 'USD'),
    _e('tax_provision', 'Tax provision', 'Money set aside for tax: [costs] tax_provision_rate times positive '
       'calendar-year-to-date income, released when income falls. It rests on paper income. Not tax advice.',
       'rate x max(0, income year to date)', 'USD'),
    _e('liquid', 'Liquid capital', 'Cash plus positions that can be exited within a day. Every position here is a '
       'Binance spot or perpetual position, so liquid capital equals NAV.', 'cash + positions exitable within a day',
       'USD'),
    _e('solvency_reserve', 'Solvency reserve', 'Months of operating costs NAV must cover, set by a solvency directive '
       '([ceo] default_reserve_months without one). Below it, floors put at risk only what is above their share of '
       'the reserve, in strategies that made money over the last 30 days.', 'reserve months x costs per month', 'USD'),
    _e('p_close_12m', 'Chance of closing within 12 months', 'The share of simulated runway paths that close within 12 '
       'months. Warns above [ceo] p_close_12m_warn (20%).', 'paths closed by month 12 / paths', 'probability'),
    _e('token_spend', 'Token spend against budget', 'Metered LLM token and compute costs over the last 30 days, '
       'against a cost_budget directive (or [costs] tokens_monthly_budget).', 'sum of metered charges, 30 days', 'USD'),
    _e('paper', 'Paper', 'Not real money: what the strategies would have earned live, replayed with full fees and '
       'funding on recorded public market data. Costs are real; paper income pays no bills.', None, None),
    # -- research
    _e('trials', 'Trials', 'Every variant a lab agent scored. Counting them matters: the more variants tried, the more '
       'likely the best looks good by luck.', 'count of scored candidates', 'trials'),
    _e('graduation_rate', 'Graduation rate', 'The share of candidates scored on the test window that passed the gate.',
       'graduates / test-window scores', 'percent'),
    _e('deflated_sharpe', 'Deflated Sharpe ratio', 'The probability that a Sharpe ratio is above zero after allowing for '
       'the number of trials and the returns\' skew and fat tails (Bailey and Lopez de Prado).',
       'P(SR* > 0 | trials, skew, kurtosis)', 'probability'),
    _e('forward_decay', 'Forward decay', 'Backtest Sharpe against forward Sharpe for the same frozen strategy. A big gap '
       'means the backtest was overfitted.', 'backtest Sharpe - forward Sharpe', 'ratio'),
    _e('strategy_half_life', 'Strategy half-life', 'How long a strategy\'s forward edge lasts: days until its rolling '
       'forward Sharpe falls to half its first value.', 'days to half the initial forward Sharpe', 'days'),
    # -- operations and governance
    _e('data_freshness', 'Data freshness', 'Age of the latest complete market day the server has marked.',
       'today - latest marked day', 'days'),
    _e('directive', 'Directive', 'A typed instruction from the CEO with a scope, parameters and a reason. It applies '
       'from the next decision point (the next close) and never changes a past result. Only typed directives are '
       'enforced; notes are not.', None, None),
    _e('alert', 'Alert', 'Raised when a headline indicator enters warn or critical and cleared when it leaves. Critical '
       'alerts go straight to the headline (Beer\'s algedonic channel).', None, None),
]

_BY_KEY = {e['key']: e for e in ENTRIES}


def entries() -> list[dict]:
    return [dict(e) for e in ENTRIES]


def get(key: str) -> dict | None:
    e = _BY_KEY.get(key)
    return dict(e) if e else None
