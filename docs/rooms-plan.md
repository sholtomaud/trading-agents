# Plan amendment: fund, floors, rooms and learning agents

Dec 17, 2026. Amends [web-app-plan.md](web-app-plan.md). **Status: approved Dec 17, 2026**, with the decisions recorded at the end.

## What changes

The web-app plan only ports the three frozen paper-trial candidates. Its rule is that a new strategy
joins only by being frozen in velez-agent first, and it leaves out the Swift NEAT fleet, incubator and
VSM views because they train and trade on synthetic data.

This amendment keeps the evidence rules and drops the restriction. Agents in this app keep learning
on **real** market data, search for new methods, and enter the trading floor when they show an edge
that survives the same gate the frozen candidates passed. The app shows all of it, from a single
agent's training run up to the whole fund.

Phase 1 (the live trading floor for the agents that exist now) is already built: see the Trading
floor page and `server/trading_agents/floor.py`.

## Hierarchy

| Level | What it is | Who manages it | What it is judged on |
| --- | --- | --- | --- |
| **Fund** | All floors, one capital pool | Fund manager | Total forward paper P&L, drawdown and risk across floors |
| **Floor** | Agents trading on paper with real prices (the current Trading floor is the first) | Floor manager | Forward paper results of its agents; risk limits; capital allocation between agents |
| **Room** | A team of agents searching for strategies, sharing a compute budget | Room manager | Graduations to a floor and how those graduates do afterwards, not backtest scores |
| **Agent** | One learner: a method family, its search state and its candidates | Itself, within its room's rules | Out-of-sample results after costs, counted against every trial it ran |

Managers are rule-based and advisory in paper mode. They allocate compute and paper capital and
report breaches. They never trade, and nothing they decide touches real money.

## How an agent learns

1. **Real data only.** Binance public archive (`data.binance.vision`): spot and perp klines, funding,
   premium index, for as many symbols as the room is given. Downloads are cached on the host and
   shared by every room.
2. **Fixed windows.** Train, validation and test windows, as velez-agent does. Fitness sees only
   training data. Validation picks. The test window is scored once per candidate and recorded
   whatever it says.
3. **Full costs.** The same fees, slippage and funding as the paper broker. Doubled costs are a
   standard robustness check.
4. **Every trial counts.** Each agent logs every configuration it evaluates. Reported results come
   with N trials and the deflated Sharpe ratio (already in `vendor/velez_research/report`), next to
   buy-and-hold and a simple rule on the same data.
5. **Novelty.** Method families are plug-ins. Starting set: the vendored velez_gate genome, trend and
   volatility targeting, and funding carry. New families are added over time: mean reversion,
   breakout, cross-asset and relative value, regime switching, and small numpy models. Within a room,
   a diversity archive (MAP-Elites style, keyed on behaviour such as holding time, turnover and
   market exposure) rewards candidates that differ from what is already there. That way the room keeps
   exploring instead of converging on one idea.
6. **Graduation.** A candidate that passes the gate is frozen (genome, data cut-off and code hash) and
   joins a floor as a **forward paper trial**. That is the only place its results count as evidence.
   It stays frozen. Its agent may keep training a challenger, which can only replace it through the
   gate again.
7. **Strikes.** A floor agent that breaches its drawdown limit, or falls below its benchmark for long
   enough, gets strikes. Three strikes send it back to its room, as in the Swift floor manager.

## Compute on a laptop

- A worker pool sized from the machine: by default CPU cores minus one, with a memory cap and
  `nice` priority. It can be set in `[compute]` in the .ini. In the container it also respects the
  container's CPU and memory limits.
- Jobs (one candidate evaluation, or one generation of a search) queue in SQLite. Rooms get shares of
  the pool. The room manager moves share toward rooms whose graduates do well on the floor.
- Pause, resume and a "quiet hours" schedule, so training doesn't take the laptop over. Optional:
  pause on battery.
- Many agents train at once. The limit is the pool, not a fixed count.

## What the app shows, micro to macro

| Level | Views |
| --- | --- |
| Agent | State (searching, evaluating, graduated, struck), method family, training curve (train and validation fitness by generation), trials run, best candidates with test result and deflated Sharpe, compute used |
| Room | Leaderboard, diversity map, compute share and use, graduations and how they did afterwards, strikes |
| Floor | Phase 1 page (live exposure, unrealised P&L, cash ledger, risk limits), plus P&L attribution, correlation between agents, VaR and drawdown history, capital allocation |
| Fund | Floors ranked by forward paper results, combined exposure and drawdown, risk budget use, cash in and out |

Backtest numbers are always labelled "backtest (train/validation/test)", and floor numbers "forward
paper". Rankings of agents, rooms and floors use forward paper results only. Training views may show
backtest scores, but never rank a room by them.

## Work packages

| # | Package | Depends on | Done when (automated tests unless stated) |
| --- | --- | --- | --- |
| 8 | Job runner and compute pool | 7 | Jobs run in parallel up to the configured pool; pause/resume; a killed job is retried; pool size follows cores and limits |
| 9 | Data cache for many symbols | 8 | Archive downloads cached and reused; checksums; offline fixtures for tests |
| 10 | Agent and method plug-in API, trial ledger | 8, 9 | The three vendored engines run as plug-ins and reproduce their golden test-window results; every evaluation lands in the ledger |
| 11 | Rooms, diversity archive, room manager | 10 | A room on fixture data runs generations, fills the archive, shares compute; deterministic with a seed |
| 12 | Graduation gate and freezing | 10 | A candidate that passes is frozen with code hash and joins the floor as a forward trial; one that fails cannot; deflated Sharpe and N recorded |
| 13 | Floor manager v2 and strikes | 12, phase 1 | Capital allocation, strikes, demotion, correlation and VaR, on real paper marks |
| 14 | Fund manager and multiple floors | 13 | Floors ranked on forward results; fund-level exposure and drawdown |
| 15 | Pages: agent, room, fund | 11 to 14 | Playwright screenshot and aria tests for each, recorded in the pinned image |
| 16 | New method families | 10 | Each family has unit tests on synthetic data for its mechanics, and is judged only on real data |

All of it is built test-first, as the rest of the repository is.

## Decisions (Dec 17, 2026)

1. **Fully automated.** Rooms freeze and graduate their own candidates through the gate, with no
   human sign-off. Graduates join a floor as forward paper trials only (no exchange keys).
2. **The gate** is velez-agent's: test Sharpe ≥ 1.0, at least 30 test trades, beats buy-and-hold on
   the test window, all after full costs. The deflated Sharpe ratio and the number of trials are
   recorded with every graduate.
3. **The laptop keeps working.** The pool adapts to load: it adds workers only while CPU and memory
   leave headroom for the owner's other apps, and sheds them when they don't. Pause, quiet hours and
   pause-on-battery stay available. Dependencies stay current through Dependabot and the weekly audit.
4. **All symbols are allowed.** By default rooms draw from Binance USDT pairs that have a USD-M
   perpetual, ranked by volume. The universe size and a disk cap for the cache are set in `[data]`.
5. **Floors (default, owner may change):** one per style. *Directional* holds strategies that take
   market risk; *Market-neutral* holds hedged ones such as carry. The fund manager compares the two.
6. **First method families (default):** the three vendored engines (velez_gate genome, trend and
   volatility target, funding carry), then mean reversion and breakout. Since Dec 2026 also three that
   decide on 1, 3, 5, 15 and 30 minute bars (`minute_reversal`, `minute_breakout`, `lead_lag`), searched
   by the rooms in `[lab] minute_rooms` with the same windows, full costs and gate. They read only the
   windows and 21 days before them (`lab/work.py`, `span`).

## Amendment 2 (Dec 17, 2026): a shared strategy pool, traders and the fund overview

The owner's direction: strategies are not a fixed list. Thousands of agents keep discovering them,
monitoring bots rank them, and any agent on a floor can trade any strategy in that floor's pool.
Strategies are shared within a floor, not owned by one agent, and a floor's pool is its edge over
other floors. Gate settings are the bots' job to tune, not the owner's.

### Entities

| Entity | What it is |
| --- | --- |
| **Strategy** | A frozen recipe: method family, parameters, symbols, code hash, data cut-off. It belongs to one floor's pool. Sources: `seed` (the three velez-agent candidates, now just named entries: `hourly_5x` and `trend_1d` on Directional, `carry_btc_eth` on Market-neutral) and `lab` (every gate graduate, named after its family and agent). |
| **Trader** | An agent on a floor that picks strategies from the pool and splits its capital between them. Styles: `top1`, `top3`, `inverse_vol`, `momentum`, `diversifier`. Several traders can hold the same strategy. |
| **Floor supervisor** | Splits the floor's capital between its traders on their forward results, and tunes the test-window gate. |
| **Room manager** | Tunes when its agents may spend a test-window score, to keep within a budget. |
| **Fund manager** | Ranks floors on forward results and shows them side by side. |

### Rules

1. **Forward paper decides.** Every strategy is replayed forward from its data cut-off to the latest
   complete archive day, with full costs, once a day. The leaderboard ranks on forward Sharpe once a
   strategy has `min_days` (default 14) forward days. Before that it is *warming up* and unranked.
   Backtest numbers are shown next to it, labelled, and never decide a rank.
2. **No lookahead in allocation.** Traders and supervisors rebalance at a day's close, using only
   forward results up to that close, and the new weights apply from the next day.
3. **Probation and retirement.** A ranked strategy whose forward drawdown passes the floor's limit,
   or that trails buy-and-hold for 30 days, goes on probation (traders drop it). Three probations
   retire it. Retired strategies stay listed.
4. **The bots tune the gate, inside hard bounds.** Room managers move `min_validation_sharpe` to keep
   test-window scores within a daily budget per room. Floor supervisors move `gate_min_sharpe` up
   when graduates do badly forward and down when nothing has graduated for a while. Both stay within
   bounds set in the .ini. Every change is logged with its reason and shown in the app.
   `gate_min_trades` and the beats-buy-and-hold rule do not move. The deflated Sharpe and number of
   trials are still recorded with every verdict, so a looser gate is visible as weaker evidence.

### Views

- **Home is the fund overview.** Floors side by side, ranked, with their equity curves on one chart,
  the top strategies across floors, the lab's pulse (agents training, trials, workers), and the gate
  settings the bots chose.
- **Floor page.** Its strategy leaderboard, its traders and their capital, and its supervisor's rule.
- **Strategy page.** Forward equity against buy-and-hold, the frozen backtest, who discovered it and
  which traders hold it. A seed links to its trial page.
- **Agents.** Trainees (the lab) and traders (the floors) in one place.
- **Ticker and world clock** on every page: latest prices from the live feed, scrolling, marked stale
  when the feed is; local time, UTC, and whether New York, London, Frankfurt, Tokyo, Hong Kong and
  Sydney are open. Crypto is 24/7.

### API

`GET /api/fund`, `/api/floors`, `/api/floors/{id}`, `/api/strategies?floor=&status=`,
`/api/strategies/{id}`, `/api/traders/{id}`, `/api/lab/tuning`, `/api/ticker`. The models are in
`server/trading_agents/models.py`. No new stream message types; pages poll.
