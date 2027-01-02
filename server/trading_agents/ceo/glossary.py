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
       'suggests, how long until the fund cannot pay its bills?". Unknown until you enter costs in Settings.',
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
    _e('tax_provision', 'Tax provision', 'Money set aside for tax: the share you set in Settings times positive '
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
       'against a cost_budget directive (or the monthly budget in Settings).', 'sum of metered charges, 30 days', 'USD'),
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
    # -- the fund's structure: what a newcomer meets first (issue #10)
    _e('floor', 'Floor', 'A group of trader agents sharing one pool of strategies and one paper capital. Directional '
       'holds strategies that take market risk; Market-neutral holds hedged ones such as carry. Floors are ranked '
       'against each other on forward paper results.', None, None),
    _e('floor_in_market', 'In the market', 'How much of the floor\'s money is with strategies that hold a position now. '
       'The rest is with strategies waiting for a signal, or with no strategy, and does not move with prices.',
       'sum of trader capital x weight over strategies holding a position', 'USD'),
    _e('floor_hedged', 'Hedged', 'The share of the floor\'s positions protected by an equal position on the other side of '
       'the same coin in the same strategy, or by a BTC short its traders hold as a hedge. 100% means a price move cancels out; 0% means nothing is hedged.',
       '2 x hedged long / gross exposure', 'percent'),
    _e('risk_call', 'Risk decision', 'What a trader decided at the daily close about its own risk. Kept: it holds what its '
       'strategies hold. Hedged: it keeps them and shorts BTC against them. Cut: it sold part, or all, to cash. The '
       'traders decide; directives set the limits they work to.', None, None),
    _e('floor_scenario', 'If prices move', 'What the positions held now would gain or lose in that move. Arithmetic on '
       'today\'s positions, not a forecast, and it assumes nobody trades on the way.', 'net exposure x move', 'USD'),
    _e('floor_market', 'Market', 'Coin means the coin itself was bought. Future means a perpetual future: a contract that '
       'follows the coin\'s price and can also be sold short.', None, None),
    _e('strategy', 'Strategy', 'A frozen recipe: a method family, its parameters, the symbols it trades, the code '
       'hash and the data cut-off. It belongs to one floor\'s pool and never changes once frozen. Seeds came from '
       'velez-agent; every other strategy is a lab graduate.', None, None),
    _e('seed', 'Seed trial', 'One of the three velez-agent candidates the fund started from (hourly 5x, trend 1d and '
       'BTC+ETH carry). Each runs as its own 90-day paper trial on $10,000 and also sits in a floor\'s pool as a '
       'seed strategy.', None, None),
    _e('source', 'Source', 'Where a strategy came from: seed (a velez-agent candidate) or lab (a candidate a trainee '
       'agent found that passed the gate).', None, None),
    _e('family', 'Method family', 'The kind of rule a strategy uses: velez_gate (the evolved genome), trend (trend '
       'and volatility targeting), carry (funding carry), mean_reversion or breakout, on '
       'hourly to daily bars; or minute_reversal, minute_breakout or lead_lag, on 1 to 30 minute bars; or explorer, whose agents find their own speed, direction, coins and size. The lab '
       'searches each family\'s parameters.', None, None),
    _e('discovered_by', 'Discovered by', 'The trainee agent whose search found the strategy, or velez-agent for a '
       'seed.', None, None),
    _e('trader', 'Trader', 'An agent on a floor that picks strategies from the floor\'s pool and splits its capital '
       'between them by its style, rebalancing at a day\'s close. Several traders can hold the same strategy.',
       None, None),
    _e('trader_style', 'Trader style', 'How a trader picks and weights strategies: Top 1 (all in the best-ranked), '
       'Top 3 (equal weights in the three best), Inverse volatility (the five best, weighted by 1 / volatility), '
       'Momentum (up to three with the best recent return) or Diversifier (the best plus up to two that move least '
       'with it).', None, None),
    _e('traders_holding', 'Traders holding it', 'How many of the floor\'s traders have capital in the strategy now.',
       None, 'count'),
    _e('holdings', 'Holdings', 'The strategies a trader holds and the share of its capital in each.', None, 'share'),
    _e('capital', 'Capital', 'The paper capital the floor supervisor gives a trader now. It is re-split between traders '
       'on their forward results.', None, 'USD'),
    _e('capital_share', 'Share of the floor', 'A trader\'s capital as a share of its floor\'s capital.',
       'capital_trader / capital_floor', 'share'),
    _e('rebalance', 'Rebalance', 'A trader re-picking its strategies and weights at a day\'s close, using only forward '
       'results up to that close. New weights apply from the next day, so there is no lookahead.', None, None),
    _e('supervisor_rule', 'Supervisor rule', 'How the floor supervisor splits capital between its traders: every '
       '[fund] supervisor_every_days days, in proportion to their positive Sharpe over the last 30 forward days, with '
       'at least [fund] min_trader_share each.', None, None),
    _e('room', 'Room', 'A team of trainee agents in the lab searching for strategies, sharing a compute budget and a '
       'diversity archive. Each room feeds one floor.', None, None),
    _e('trainee', 'Trainee agent', 'One learner in the lab: a method family, its search state and its candidates. It '
       'searches on the train window, is picked on validation, and sends its best candidate to the gate.', None, None),
    _e('agent_state', 'State', 'What an agent is doing. A trainee: searching, evaluating, graduated, struck or retired. '
       'A seed trial: waiting (no complete day yet), flat (no position) or in position.', None, None),
    _e('generation', 'Generation', 'One round of a trainee\'s search: it tries [lab] children variants of its current '
       'best and keeps the best on the train window.', None, 'count'),
    _e('candidate', 'Candidate', 'One configuration (family, parameters, symbols) a trainee scored. Thousands are '
       'scored each hour; each is a row in the trial ledger. Its scores are backtests and never rank it on a floor; '
       'only a candidate that passes the gate becomes a strategy.', None, None),
    _e('train_sharpe', 'Train Sharpe', 'Sharpe ratio on the train window, after full costs. The search optimises it, '
       'so it is the most overfit number here.', None, None),
    _e('validation_sharpe', 'Validation Sharpe', 'Sharpe ratio on the validation window, which the search never sees. '
       'It picks which candidates go on to the test window (the room manager tunes the threshold).', None, None),
    _e('test_window', 'Test window', 'The last stretch of history before the data cut-off. Each candidate is scored on '
       'it once, whatever it says, and that score goes to the gate.', None, None),
    _e('window', 'Window', 'The span of history a number was computed on: train, validation, test, or forward paper '
       '(after the data cut-off).', None, None),
    _e('gate', 'Graduation gate', 'What a candidate must pass to become a strategy, all on the test window after full '
       'costs: Sharpe at least gate_min_sharpe, at least gate_min_trades trades, and beating buy-and-hold. The bots '
       'tune the Sharpe thresholds inside the [tuning] bounds; the trade count and the buy-and-hold rule never move.',
       None, None),
    _e('tuning_bounds', 'Tuning bounds', 'The hard limits the bots may move a gate setting between, set in [tuning]. '
       'Every change is logged with who made it and why.', None, None),
    _e('compute_share', 'Compute share', 'The room\'s share of the job pool\'s worker slots. The room manager moves '
       'share toward rooms whose graduates do well forward.', None, 'share'),
    _e('diversity_archive', 'Diversity archive', 'A grid of behaviours (holding time, turnover, net exposure, long '
       'share) per room. A candidate in an empty cell gets a novelty bonus, so the room keeps exploring.', None,
       'cells filled / cells'),
    _e('last_activity', 'Last activity', 'When the agent last finished a generation or a test.', None, None),
    _e('leaderboard', 'Leaderboard', 'Strategies ranked on forward paper Sharpe. Only strategies with at least '
       '[strategies] min_days forward days rank; backtests never decide a rank. The top 100 are shown first.',
       None, None),
    _e('rank', 'Rank', 'Position on the leaderboard by forward paper Sharpe among strategies with at least '
       '[strategies] min_days forward days. A dash means not ranked yet (warming up) or out (probation, retired).',
       None, None),
    _e('strategy_status', 'Status', 'Where a strategy stands: warming up (fewer than min_days forward days, unranked), '
       'active (ranked, tradable), probation (traders drop it) or retired (after its third probation).', None, None),
    _e('warming_up', 'Warming up', 'A strategy with fewer than [strategies] min_days forward paper days. It is shown '
       'but not ranked, because a few days say almost nothing.', None, None),
    _e('probation', 'Probation', 'A ranked strategy whose forward drawdown passes [risk] max_trial_drawdown, or that has '
       'trailed buy-and-hold for [strategies] trail_days days running. Traders drop it; it can recover.', None, None),
    _e('retired', 'Retired', 'A strategy put on probation [strategies] probations_to_retire times. It stays listed, '
       'with its record, but no trader may hold it.', None, None),
    _e('forward_paper', 'Forward paper', 'Results replayed on real prices after the data cut-off, day by day, with full '
       'fees and funding: what the frozen strategy would have earned live. This is the only evidence that ranks.',
       None, None),
    _e('backtest', 'Backtest', 'Results on history the strategy was chosen on (train, validation, test windows). Shown '
       'greyed for context; a backtest can be overfit, so it never decides a rank.', None, None),
    _e('forward_days', 'Forward days', 'Complete days of forward paper results so far.', None, 'days'),
    _e('forward_start', 'Forward start', 'The first day of forward paper results: the day after the data cut-off.',
       None, 'date'),
    _e('frozen_on', 'Frozen on', 'When the strategy\'s definition was fixed. It has seen no data after its cut-off.',
       None, 'date'),
    _e('code_hash', 'Code hash', 'A fingerprint of the engine code that trades the strategy, so a later code change '
       'cannot silently alter a frozen result.', None, None),
    _e('parameters', 'Parameters', 'The settings of the strategy\'s method family, exactly as frozen (for example '
       'lookbacks, thresholds, leverage).', None, None),
    _e('symbols', 'Symbols', 'The markets the strategy trades, as Binance symbols.', None, None),
    _e('sparkline', 'Last 60 days', 'The forward equity curve over the last 60 days, drawn small. Green ends up, red '
       'ends down.', None, None),
    _e('equity', 'Equity', 'Paper capital plus realised and unrealised P&L, after fees and funding, at the latest mark.',
       'capital + realised + unrealised - fees - funding', 'USD'),
    _e('forward_return', 'Forward return', 'The change in equity since the forward start, after full costs.',
       'equity_now / equity_start - 1', '%'),
    _e('vs_benchmark', 'vs buy & hold', 'Forward return minus the buy-and-hold return on the same days and capital, '
       'in percentage points. Above zero means it beat simply holding.', 'return - benchmark return', 'pp'),
    _e('current_drawdown', 'Current drawdown', 'How far equity is now below its highest mark so far.',
       '1 - equity_now / max(equity)', '%'),
    _e('trading_income', 'Trading income', 'What the strategies would have earned (paper): the change in fund equity '
       'from trading. It pays no real bills until there is real capital.', None, 'USD'),
    _e('costs', 'Costs', 'Operating costs: hosting, salary, LLM tokens, compute and other fixed costs from Settings, '
       'plus metered fees and funding. These are real (or configured) money.', None, 'USD'),
    _e('reserve', 'Reserve required', 'The liquid capital the fund must keep to pay its next months of operating costs '
       '(the solvency directive, or [ceo] reserve months).', 'months x monthly operating costs', 'USD'),
    _e('reserve_coverage', 'Reserve coverage', 'Liquid capital as a multiple of the reserve required. Below 1x the '
       'solvency directive is breached.', 'liquid / reserve required', 'x'),
    _e('forecast_horizon', 'Forecast horizon', 'How far ahead the runway simulation runs. A path that survives the '
       'whole horizon reads "beyond".', None, 'months'),
    _e('forecast_prior', 'Prior', 'The sceptical starting belief about each strategy\'s edge before forward days: '
       'centred on zero edge, Student-t for fat tails ([ceo] prior_edge_annual sets its width).', None, None),
    _e('forecast_evidence', 'Evidence', 'How many forward paper days the forecast learnt from. Few days mean a wide band.',
       None, 'days'),
    _e('forecast_seed', 'Seed', 'The random seed of the Monte Carlo run, so the same inputs give the same forecast.',
       None, None),
    _e('forecast_run', 'Run at', 'When the forecast ran. It runs nightly after the daily marks, and every run is kept.',
       None, None),
    _e('pnl', 'P&L', 'Profit and loss after fees and funding, in dollars of paper capital.', None, 'USD'),
    _e('unrealised_pnl', 'Unrealised P&L', 'Profit or loss on positions still open, marked to the latest price.',
       None, 'USD'),
    _e('live_pnl', 'Live estimate', 'What the positions held at the last daily mark have gained or lost since, at the '
       'latest streamed prices. Trades made after that mark are not in it until Binance publishes the day. Official '
       'P&L is marked once a day.', 'sum of side x units x (live price - price at the last mark)', 'USD'),
    _e('realised_pnl', 'Realised P&L', 'Profit or loss locked in by closed trades, after fees.', None, 'USD'),
    _e('fees', 'Fees', 'Exchange fees and slippage charged on every trade, as the vendored engines charge them.',
       None, 'USD'),
    _e('funding', 'Funding', 'Perpetual-futures funding paid or received while a perp position is open.', None, 'USD'),
    _e('cash', 'Cash', 'Paper money not tied up in a position, after fees and funding paid so far.', None, 'USD'),
    _e('cash_in', 'Cash in', 'Paper capital put into the trial at its start.', None, 'USD'),
    _e('deployed', 'Deployed', 'Paper capital in open positions now, at entry.', None, 'USD'),
    _e('notional', 'Notional', 'The dollar size of a position: units times price.', 'units x price', 'USD'),
    _e('position', 'Position', 'An open trade: what is held, which side, its size and entry.', None, None),
    _e('worst_day', 'Worst day', 'The largest one-day loss in the daily marks so far.', None, '%'),
    _e('price_age', 'Price age', 'How long ago the live price used for the intraday estimate arrived. Old prices make '
       'the estimate stale; official marks are daily.', None, 'seconds'),
    _e('next_decision', 'Next decision', 'When the agent next decides: the next bar close for an hourly strategy, the '
       'next daily close for the others. It is replayed once Binance publishes that day\'s data; with the live desk on, '
       'the strategy also decides at the close itself.', None, None),
    _e('cadence', 'Decides', 'How often the strategy may trade: at the close of each of its own bars, such as every hour, '
       'every 4 hours or every day. Its frozen rules set this, and at most closes it changes nothing.', None, None),
    _e('desk_equity', 'Paper book now', 'The strategy\'s own $10,000 paper book at its last decision, after costs. An '
       'estimate between daily marks; ranks use the daily marks.', None, 'USD'),
    _e('engine', 'Engine', 'The vendored velez-agent code that turns prices into the trial\'s trades and P&L.', None,
       None),
    _e('planned_days', 'Planned days', 'How long the paper trial is meant to run before a verdict.', None, 'days'),
    _e('trades', 'Trades', 'Closed round trips, each an entry and its exit, counted after the trade closes.', None, 'count'),
    _e('directive', 'Directive', 'A typed instruction from the CEO with a scope, parameters and a reason. It applies '
       'from the next decision point (the next close) and never changes a past result. Only typed directives are '
       'enforced; notes are not.', None, None),
    _e('market_24h', 'Market change, 24 hours', 'How far the price moved in the last 24 hours. A share is priced by a token '
       'that follows it and trades around the clock, so this is not the change since its exchange last closed.',
       'price now / price 24 hours ago - 1', '%'),
    _e('market_30d', 'Market change, 30 days', 'How far the price moved in 30 days. A sector is the plain average of its '
       'shares. Our fund shows a dash until it has 30 days of paper results.', 'price now / price 30 days ago - 1', '%'),
    _e('vs_sp500', 'Against the S&P 500', 'The 30-day change minus that of the S&P 500 fund (SPY). Above zero means it did '
       'better than a plain index fund.', '30-day change - SPY 30-day change', 'pp'),
    # -- simulations (docs/simulations.md): simulated money on made-up markets
    _e('sim_open', 'Funds still open', 'Simulated funds that could pay their costs to the last day. A fund closes at the '
       'first daily close at which it holds less than [ceo] close_reserve_months months of costs.', None, 'runs'),
    _e('sim_top_up', 'Money you would add', 'The extra money from you that would have kept at least 9 in 10 of the '
       'simulated funds open to the last day. It is only as good as the made-up markets behind it.',
       'the smallest amount at least 90% of runs needed no more than', 'USD'),
    _e('sim_ending', 'Ending', 'Simulated money left on the last day, or on the day the fund closed, after trading '
       'costs and every monthly cost. Typical is the middle run: half ended with more and half with less.', None, 'USD'),
    _e('sim_holding', 'Holding bitcoin', 'What would be left if the same starting money had been held in bitcoin on the '
       'same made-up market, paying the same monthly costs.', None, 'USD'),
    _e('sim_money', 'Money left', 'The simulated fund\'s money at the last daily close: starting money, plus what trading '
       'made, minus costs paid.', None, 'USD'),
    _e('sim_trading', 'Made by trading', 'What trading had made or lost by the last daily close, after fees and funding '
       'and before the monthly costs.', None, 'USD'),
    _e('sim_market', 'Made-up bitcoin price', 'Bitcoin\'s price on this run\'s made-up market: recorded days in a new '
       'order, with randomness on top. It is not a forecast.', None, 'USD'),
    _e('sim_in_it', 'Money in it', 'Simulated dollars the traders had in this strategy at the last daily close.', None, 'USD'),
    _e('sim_made', 'Made so far', 'What the money the traders put in this strategy had made or lost by the last daily '
       'close.', None, 'USD'),
    _e('sim_average', 'Average fund', 'What the simulated funds made, lost or paid on average. Averages add up, so the '
       'lines run from the starting money to what was left.', 'sum over the funds / number of funds', 'USD'),
    _e('sim_luck', 'Bad luck and good luck', '1 simulated fund in 10 did worse than the bad-luck amount and 1 in 10 did '
       'better than the good-luck amount.', '10th and 90th percentile', 'USD'),
    _e('sim_pay', 'Could pay you', 'The share of simulated funds that could pay you this much after tax when the simulation '
       'ended. Hosting is paid first. Pay starts at nothing and goes up a step when the profit covers it.',
       'funds that could pay / all funds', '%'),
    _e('alert', 'Alert', 'Raised when a headline indicator enters warn or critical and cleared when it leaves. Critical '
       'alerts go straight to the headline (Beer\'s algedonic channel).', None, None),
]

_BY_KEY = {e['key']: e for e in ENTRIES}


def entries() -> list[dict]:
    return [dict(e) for e in ENTRIES]


def get(key: str) -> dict | None:
    e = _BY_KEY.get(key)
    return dict(e) if e else None
