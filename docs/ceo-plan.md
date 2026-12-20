# Plan amendment 3: the CEO's view, directives, role views and an assistant that reads the page

Dec 18, 2026. Amends [rooms-plan.md](rooms-plan.md). **Status: proposed, awaiting the owner's approval.**

## What the owner asked for

- The owner comes in as the fund's CEO. They want a headline with only a few indicators, and the
  ability to drill into everything below it.
- The fund has to pay its way: hosting, LLM tokens, exchange fees, tax and the CEO's salary. If it
  can't, it closes, so the headline needs a "time until close".
- The CEO gives directives that reach every floor and agent, for example "we can't hold negative
  positions the whole time" and "we must generate cash flow".
- Different people see different views: CEO, floor managers, traders.
- An assistant panel. On any page the user can ask "what does this page tell me?", and the LLM
  knows which page they are on and what it shows.
- A view on hosting: one container per agent on Kubernetes, or one machine.

## One honest limit first

Everything trades on **paper**. Paper P&L pays no real bills, while hosting, tokens and salary are
real money. So the treasury shows two lines that are never mixed:

- **Costs**, which are real.
- **Trading income**, which is paper: what the strategies would have earned live.

Until there is real capital, "time until close" answers this question: *if paper results were real
and continued as the evidence suggests, how long until the fund cannot cover its costs?* Every
screen says so. Real capital, a real exchange and real tax need a separate decision.

## The CEO headline: five numbers

The CEO page shows these five, each with a trend arrow and a status colour. Everything else is one
click down.

| # | Indicator | What it answers | Alert when (defaults, set in the .ini) |
| --- | --- | --- | --- |
| 1 | **Runway**: months until the fund can't cover its costs. Median, with an 80% band and the chance of closing within 12 months | Are we going to survive? | P(close within 12 months) > 20%, or median runway < 6 months |
| 2 | **Net cash flow, last 30 days**: trading income (paper) minus every cost | Are we paying our way? | Negative 2 months running |
| 3 | **Drawdown against the limit**: the fall from the high-water mark as a share of the allowed maximum | How close are we to the line? | Over 50% of the limit warns; over 80% is critical |
| 4 | **Return after costs vs benchmark**: since inception and over 90 days, with Sharpe | Is the edge real? | Trailing buy-and-hold for 90 days |
| 5 | **Directive compliance** (solvency first): directives in force, and how many are breached now | Is the fund doing what I said? | Any breach |

### Why a Bayesian forecast

There are only a couple of weeks of forward results, so any single runway number would be false
precision. The forecast works like this:

- **Returns.** Each strategy's daily return gets a sceptical prior, centred on zero edge and
  Student-t shaped for fat tails. Forward paper days update it.
- **Costs.** Fixed costs come from the .ini. Variable costs (tokens, fees, funding) get their own
  uncertainty from what has been metered.
- **Simulation.** Monte Carlo over the next 24 months gives the runway distribution and the chance
  of closing.
- **Honesty.** With little data the band is wide, and the screen says why. The band narrows only as
  real forward days accrue. That is the point.

The forecast runs nightly after the daily marks. Each run is stored, so the CEO can see how the
forecast itself has moved.

## Drilling down: the standard measures

| Area | Measures |
| --- | --- |
| Performance | NAV, high-water mark; MTD, QTD, YTD and since-inception returns; annualised volatility; Sharpe, Sortino and Calmar; max drawdown and its duration; beta and correlation to BTC; hit rate, profit factor |
| Risk | Gross and net exposure, leverage, VaR and CVaR (95%, 99%, historical), concentration (largest position, HHI), liquidity (days to exit at a share of volume), correlation between strategies and between floors |
| Treasury | Costs by type (hosting, tokens, exchange fees, funding, salary, tax provision); cost ratio (annual costs ÷ NAV, the expense-ratio equivalent); break-even return needed; cash in and cash out |
| Research | Trials run, graduation rate, deflated Sharpe of graduates, **forward decay** (backtest Sharpe vs forward Sharpe; a big gap means overfitting), strategy half-life, discoveries per week |
| Operations | Data freshness, feed uptime, job failures, compute use, token spend against budget |

Each one is defined once, with its formula, in a glossary that the pages and the assistant share.

## Stafford Beer's Viable System Model, as the shape of the app

Beer's model fits this hierarchy closely, and it says which signals go where:

| VSM system | Here | Its view |
| --- | --- | --- |
| 5: policy, identity | CEO | Headline, directives |
| 4: intelligence, the future | Lab and the forecast | Runway forecast, research pipeline, forward decay |
| 3: control, resources | Floor supervisors, the fund manager | Capital allocation, floor ranking |
| 3*: audit | Integrity checks | Test-window usage, trial counts, data freshness, directive audit |
| 2: coordination | Risk limits | Breaches, anti-oscillation rules (cooldown between rebalances) |
| 1: operations | Traders and strategies | Positions, P&L, trades |

Beer's **algedonic channel** is the alert path: a critical signal skips the levels in between and
lands on the CEO's headline at once. Ordinary signals roll up one level at a time.

## Role views

Yes: each role gets its own landing view over the same data. It's the same app and the same API, so
the numbers can't disagree.

| Role | Lands on | Sees first |
| --- | --- | --- |
| CEO | The five-number headline | Alerts, directives, floors in one line each |
| Fund manager | The fund overview (today's Home) | Floors ranked, top strategies |
| Floor manager | Their floor | Traders, leaderboard, limits, breaches |
| Trader | Their book | Holdings, rebalances, P&L |
| Head of research | Trainees and the lab | Pipeline, forward decay, compute |
| Risk | The risk page | Exposure, VaR, breaches, directive audit |

A role switcher sits in the header. Everything stays one click away for every role. There is no
access control yet (single user). Roles decide what you see first, not what you may see.

## Directives: the CEO's input to every agent

A directive has these parts:

- A **scope**: the fund, a floor, a trader, a strategy or a room.
- A **type** from a fixed list that the code enforces.
- **Parameters**, the time it was issued, an optional expiry, and the CEO's own words as the
  reason.

Directives are versioned and never edited in place, so the history shows who decided what and when.

Starting types:

| Type | Enforced by | Example |
| --- | --- | --- |
| `solvency` | The fund manager and floor supervisors. The fund must always be able to pay its bills: liquid capital (cash plus positions that can be exited within a day) must cover the next N months of operating costs (hosting, salary, tokens, fees, tax provision). Allocations that would breach the reserve are refused, and when the reserve runs low, capital shifts toward short-horizon, cash-generating strategies | "The fund, given all expenses, must always remain solvent" |
| `long_hold` | Floor supervisors. A long-horizon holding may sit at a loss only while the forecast says it is likely to recover by its horizon (posterior probability of a gain at the horizon above a threshold), and only with capital outside the solvency reserve. If that probability falls below the threshold, the holding is cut back | "A $10k long held for 5 years is fine while it is likely to come good, but the bills come first" |
| `min_cash_yield` | The supervisor shifts capital toward strategies with positive realised income; the fund flags months below target | "We need to generate cash flow" |
| `max_gross_leverage`, `max_drawdown` | The risk manager and traders (these already exist as .ini limits; directives can tighten them) | |
| `symbol_ban`, `family_ban` | Traders skip them; the lab stops spawning them | |
| `cost_budget` | Token and compute spend is capped; the pool and the assistant slow down at the cap | |
| `note` | Not enforced. Shown to people and to the assistant | Free text |

Agents are numeric programs, not LLMs, so free text can't steer them reliably. Only typed
directives are enforced. The assistant can help the CEO turn words into a typed directive, and the
CEO confirms it before it takes effect.

A directive applies from the next decision point (the next close or rebalance), never backwards. It
changes no frozen strategy and no recorded result. Every breach is an event and counts against
indicator 5.

## The drill-down map: a second way to navigate

The owner's idea: a zoomable map alongside the tabs and pages, not instead of them.

- **What it shows.** It opens on the five headline indicators as blobs. Click one and it opens out,
  with animation, into what drives it. Runway opens into net cash flow, costs and the forecast. Net
  cash flow opens into floors, then traders, then strategies, then trades. Click again to go deeper,
  or back to fold up.
- **Clusters by health.** Inside a floor, agents and strategies cluster by status:
  - **Green:** doing well.
  - **Orange:** near a threshold (drawdown over half its limit, trailing its benchmark, on
    probation).
  - **Red:** breached.

  The status rules come from the server, the same ones the pages use, so the map and the tables
  never disagree.
- **Live.** Numbers update in place from the stream and the polled endpoints, as the pages do.
- **Definitions everywhere.** Every indicator, on the map and on the pages, has a hover bubble with
  its definition from the shared glossary.
- **Every node links to its page.** The map is a way in, not a separate copy of the data.

### How it's drawn

There are two ways to draw it:

- **Positioned HTML with CSS transforms and View Transitions.** This works in every browser and
  keeps text selectable and accessible.
- **HTML-in-Canvas.** Chrome 157 ships this as stable, so live HTML can be drawn inside a 2D, WebGL
  or WebGPU canvas. Safari's support is unclear, which matters on the owner's Mac.

Plan: build the map in plain positioned HTML first, and use HTML-in-Canvas as an enhancement where
the browser has it (for example, a WebGL backdrop or a very large number of nodes). Both read the same
layout description, and both are screenshot-tested.

### Learning the best arrangement

- **What is recorded.** The client counts, per map node and per page element, clicks, hovers with
  their dwell time, and the questions asked of the assistant on that element. It also records
  explicit feedback (a "useful" or "not useful" mark).
- **Where it is kept.** In local storage by default, with an option to send it to the server so
  that it survives a new browser.
- **What the LLM does with it.** When the assistant is on, it reads these weights alongside the
  standard importance of each indicator and proposes a new **layout description**. That is a small
  JSON document saying what is expanded by default, what is grouped, the cluster rules, sizes and
  order.
- **Saving.** The CEO previews a proposed layout and keeps it or discards it. Kept layouts are saved
  as named views.
- **Guardrails:**
  - The LLM arranges and emphasises; it never changes a number or a status rule.
  - It can't hide a critical alert or any of the five headline indicators. Beer's algedonic channel
    always gets through.
  - A layout is a document the CEO can inspect and undo.
- **A caution built into the prompt.** Few clicks on something can mean it is understood at a
  glance, not that it is unimportant. So clicks are weighed together with the standard importance of
  each indicator and the explicit feedback, never alone.

## Every page readable by an LLM

- **Page context.** Every page publishes a context document:
  - the page's purpose,
  - the entities it shows (with ids),
  - every number on it with its definition, its unit and its label (forward paper, backtest or
    estimate),
  - and the links to drill down.
  It sits in the page as `<script type="application/json" id="page-context">` and is also served by
  `GET /api/context?path=/floors/directional`. The client builds it from the same data it renders,
  and a test checks that the two match.
- **App functions as tools.** The read endpoints, plus "propose a directive", are described as MCP
  tools (the boba template's CLI already has an MCP server to build on). The same tool list serves
  the in-app assistant and any outside assistant, such as Claude Desktop.
- **Assistant panel.** A side panel on every page.
  - It sends the question, the current page context and the tool list to Claude through the
    server. The API key lives only on the server.
  - It can read anything. It can only *propose* directives; the CEO confirms each one.
  - Its token cost goes into the treasury as a cost, under the `cost_budget` directive.
  - It is off unless an API key is configured.

### The tools in Claude Desktop (MCP)

The same tools are served over the Model Context Protocol on stdio, so Claude Desktop (or any MCP
client) can read the fund too:

```sh
cd server && python -m trading_agents.mcp --config config.ini
```

It reads the same data directory as the server, in process, and needs no Claude credential: the
outside assistant pays for its own tokens. `propose_directive` only proposes; the CEO confirms it in
the app. To add it to Claude Desktop, put this in `claude_desktop_config.json` (Settings → Developer →
Edit Config) with absolute paths, then restart Claude Desktop:

```json
{
  "mcpServers": {
    "trading-agents": {
      "command": "/path/to/trading-agents/.venv/bin/python",
      "args": ["-m", "trading_agents.mcp", "--config", "/path/to/trading-agents/server/config.ini"],
      "cwd": "/path/to/trading-agents/server"
    }
  }
}
```

If your client ignores `cwd`, set `"env": {"PYTHONPATH": "/path/to/trading-agents/server"}` instead.

## Hosting: one machine, not a container per agent

My recommendation is a single VM (or the laptop) running a few containers: the server, the worker
pool and, later, a database. Scale up by adding worker machines that pull from the same job queue.
Don't move to Kubernetes, and don't run one container per agent. The reasons:

- **An agent isn't a process.** An agent here is a row of search state plus a job now and then. A
  thousand agents share a pool of N workers, where N is the number of cores. One container per agent
  would hold a thousand idle Python runtimes, each with numpy loaded (tens of MB each), to do the
  same work as a dozen workers.
- **Isolation where it matters already exists.** Jobs run in separate worker processes. A crash is
  retried. Memory and CPU headroom are enforced by the adaptive pool.
- **Kubernetes costs money and attention.** That means a control plane, networking, storage classes
  and upgrades. That overhead comes straight out of the runway the CEO is watching. It pays off when
  there are many services, many machines and a team to run them. That's not this fund yet.
- **The path is open if it's ever needed.** The job queue is the seam. Moving SQLite to Postgres
  lets worker containers run on several VMs, or later as a Kubernetes Job or Deployment, without
  changing the agents.

Revisit when one large VM is saturated by research and adding workers to a second VM becomes
routine. Hosting costs go into the treasury either way, so the choice shows up in the runway.

## Work packages

| # | Package | Done when (automated tests unless stated) |
| --- | --- | --- |
| 17 | Treasury and cost ledger: `[costs]` (hosting per month, CEO salary, tax provision rate), metered token and compute costs, fees and funding from trades | Net cash flow and cost ratio reproduce hand-computed figures; paper and real lines are never summed silently |
| 18 | Bayesian runway forecast | Posterior and Monte Carlo are deterministic with a seed; the band narrows with more data on synthetic mechanics tests; each nightly forecast is stored |
| 19 | CEO headline and alerts | Five indicators with thresholds; critical alerts reach the headline immediately; alert events recorded |
| 20 | Directives | Typed, versioned, scoped; enforced by traders, supervisors and lab at the next decision point; a breach is detected and recorded; never applied backwards |
| 21 | Role views | Role switcher; each role's landing view; Playwright screenshot and aria tests |
| 22 | Page context and MCP tools | Every page has a context document matching what it renders; `/api/context`; an MCP tool list over the API |
| 23 | Assistant panel | Server-side Claude call with page context and tools; directive proposals need confirmation; token cost lands in the ledger; off without a key |
| 24 | Standard measures and glossary | Every measure in the drill-down table, defined once and unit-tested |
| 25 | Hosting | A compose file for a single VM, a Postgres option for the job queue, docs |
| 26 | Drill-down map | Headline blobs open into their drivers down to trades; health clusters match the server's status rules; every node links to its page; HTML version everywhere, HTML-in-Canvas where supported; Playwright screenshot and aria tests |
| 27 | Interface learning | Click, dwell, question and feedback counts per element in local storage; the assistant proposes a layout description; preview, keep or discard; saved views; alerts and headline indicators can't be hidden |

Proposed order: 17, 18, 19 (the headline works end to end), then 20, then 22 and 23, then 26 (the
map, without learning), then 21, 24, 27 and 25. All test-first, as before.

## Open questions for the owner

1. ~~"No negative positions the whole time"~~ **Answered Dec 18:** it means the fund must always stay
   solvent after every expense. Positions may sit at a loss while they are likely to recover, but
   long holdings must be balanced by short-term cash generation that pays the bills. This becomes
   the `solvency` and `long_hold` directives above. Shorting is not banned.
2. **Numbers for the cost ledger:** hosting per month, CEO salary, and a tax provision rate. These
   are placeholders in the .ini until given. This is not tax advice; set the rate with an
   accountant.
3. **Assistant model and budget:** a Claude API key on the server, and a monthly token budget.
