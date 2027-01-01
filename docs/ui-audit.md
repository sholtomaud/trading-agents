# The app's pages: what each is for (audit, Dec 20, 2026)

Issue #10. The app grew in three plans, and each added pages without retiring the last plan's:

| Plan | Pages it added | What they know about |
| --- | --- | --- |
| [web-app-plan.md](web-app-plan.md), Dec 16 | Home (cards), Trading floor, Trials, Risk, Events | The three seed trials only |
| [rooms-plan.md](rooms-plan.md), Dec 17 | Home (fund overview), Directional, Market-neutral, Strategies, Trainees | The fund, its floors, traders, pool and lab |
| [ceo-plan.md](ceo-plan.md), Dec 18 | CEO, treasury, runway, directives | The fund's headline, money and policy |

So "Trading floor" showed three agents (the seed trials) while the real floors and their ten
traders sat on other tabs; Events logged only the seed trials; Strategies could not hold more
than a handful of rows; and hover definitions covered two pages.

## The structure now

By January 2027 the menu had nine tabs, and "how is the fund going?" took the CEO page, Home and two floor pages to
answer. The Fund page now answers it on one screen, and the menu (`client/src/services/nav.ts`) has five tabs:

| Tab | Page | Drills down to |
| --- | --- | --- |
| Fund (`/`, and the old `/ceo`) | What it is worth, up or down since it started, the sums behind that, spending, and every floor with its agents | A floor, an agent, Details |
| Training | The lab's rooms and trainee agents, and simulations of the whole fund | A trainee, a simulation |
| Markets | Gainers, losers, sectors, regions, blue chips and funds | Each panel in its own window |
| Details | Everything behind the Fund page, in the sub-tabs below | |
| Settings | Starting the fund again with new amounts, costs and salary, risk limits, alerts, the assistant, the lab | |

| Details sub-tab | Page | Drills down to |
| --- | --- | --- |
| Full report (`/details`) | The old CEO page: your money, tonight, the briefing, five numbers, alerts, directives, market panels in the margins | Treasury, runway, directives |
| Compare floors (`/floors`) | The old Home's fund overview: floors ranked, their curves, top strategies, lab pulse, gate settings | A floor, a strategy, the lab |
| Strategies | Leaderboard: the top 100 on forward paper, then the rest 100 at a time; and every lab candidate, backtest only | A strategy, a candidate |
| Map | The headline numbers, each opening into what drives it | Any page |
| Seed trials | The three velez-agent candidates on their own paper capital | One trial; live positions; risk |
| Events | Everything the fund decided, grouped by who decided it, plus the seed trials' marks and trades | |

The price tape and world clock are on Markets and Details only.

Rules that keep it this way:

- **The Fund page stays one screen.** A new number goes under Details unless it replaces one on the Fund page.
- **A new page replaces or folds an old one, or says why both stay.** Add it to the table above.
- **Every label explains itself.** A column header, tile label or fact label either carries a
  glossary key or maps to one in `client/src/services/glossary-labels.ts`; the glossary
  (`server/trading_agents/ceo/glossary.py`) defines it. `client/e2e/glossary-coverage.spec.ts`
  fails on any label that does neither, and `server/tests/test_glossary_client.py` on any key the
  glossary lacks.
- **Lists scale.** Anything that can hold thousands of rows is paged on the server.
- **Say what is happening before showing a number.** The full report opens with the briefing
  (`server/trading_agents/briefing.py`): where the money is, the last decision, why the fund is
  quiet, how it is doing and how fresh that is, in sentences. A number that would mislead says so
  in words instead: no costs entered reads "Costs not set", not a runway; a Sharpe or a benchmark
  gap on fewer than `[fund] judge_days` forward days (90) reads "Too early", not a figure or "On
  track"; the Live badge is about prices, and the briefing says the fund is marked once a day.
- **Decisions are events.** A component that decides something (a trader, a supervisor, the gate,
  the CEO's directives) writes it to the event log.

## For the assistant (ceo-plan.md, work packages 22 and 23)

The glossary keys on every label are the start of each page's context document: the assistant
can read which indicators a page shows and their definitions from the same keys the hover
bubbles use. The candidate and strategy pages expose every parameter, so "what is this strategy
and why did it pass?" has an answer on the page itself.

## Still open

- Fund-level risk (VaR, exposure across floors, directive audit) has no page; Risk covers the
  seed trials only. The CEO headline's drawdown now drills down to the fund instead.
- The leaderboard's floor, status and sort filters apply to the page shown (100 rows), not to
  every strategy; they should move to the server once the pool passes 100.
- Only gate graduates are strategies, so the leaderboard stays short while the gate is strict.
  Paper-trading every candidate that clears validation would fill it, at more compute and with
  weaker evidence per strategy; that is the owner's call.
