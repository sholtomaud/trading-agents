# Trading Agents app: stack and plan

Dec 16, 2026. Living copy: https://claude.ai/artifact/2ETSreHXiqJYG1reiqbavo

## What the app does today

VelezUI is a SwiftUI client with six tabs: Home, Pipeline, Production Floor, Incubator, Management and Events.

- **Home** (the newest, PR 182) shows the forward paper trials: equity sparkline, P&L, return vs benchmark, max drawdown, open positions and recent activity. Its data is the `forward_*.json` files (velez-run/v1, documented in `research/report/RUN_FORMAT.md`) that the daily Linux paper-trial workflow writes, plus the frozen candidate definitions.
- **The other five tabs** are live views of VelezServer, the Swift daemon (NEAT fleet, incubator, VSM/Beer indices, Kelly, VaR, events). They read a WebSocket on `ws://127.0.0.1:8766` and a `/snapshot` HTTP endpoint on 8767.

The Swift engine itself uses Accelerate, Network, Security and OSLog, so it is macOS-only. The website replaces the UI, not the engine.

## Proposed architecture: full web, agents on a server

A new repo with three parts, all running on Linux: an agent server, a browser client, and a shared message schema between them. Paper trading only for now, with no exchange keys; the app will support exchange keys when it moves to production.

### Ground rules

- **Containers.** Every app is built from a Containerfile on the latest LTS runtime (Node.js, Python). A Makefile sits beside each Containerfile and defaults to Apple's `container` CLI for running containers.
- **Few third-party libraries.** Add a dependency only when it is an industry standard backed by a large company or foundation with a regular patch cycle. Otherwise use the standard library or the browser platform.
- **Client is native web components on [boba](https://github.com/sholtomaud/boba/).** Custom Elements, ES modules and plain CSS, with boba's router, store and base class. No UI framework.
- **Agent-driven development** follows [agentic-uplift](https://github.com/sholtomaud/agentic-uplift/) to keep CI/CD standards (issue-linked commits, TDD, proof lock).
- **Bots update the repo on a regular schedule** (data refreshes, dependency updates, reports).
- **Configuration is in `.ini` files**, read with Python's built-in `configparser`.

### Components

- **Agent server: Python 3.15, FastAPI + uvicorn, asyncio.** It pulls live Binance public data (REST plus its WebSocket kline streams), steps each frozen candidate through a paper broker with full fees, stores state in SQLite, and streams to browsers on `/ws`. It reuses the existing `research/realdata/paper.py` and carry code (numpy, numba) rather than porting them. Python, not Node or Swift, because the only strategies with real-data evidence are already Python; the Swift NEAT fleet runs on synthetic data, which AGENTS.md says is not evidence.
- **Streaming protocol.** On connect the server sends a full snapshot, then small deltas (tick, fill, equity mark, lifecycle event), the same pattern as the app's DaemonMessage. The client reconnects with backoff and resyncs from a fresh snapshot.
- **Shared schema.** FastAPI publishes an OpenAPI 3.1 spec at `/openapi.json`, with browsable docs at `/docs` (Swagger UI) and `/redoc`, all generated from the Pydantic models. A small script in the repo turns the spec into the client's TypeScript types. OpenAPI does not describe WebSocket messages, so the stream's message models are also listed in the spec's components, and an AsyncAPI file is generated for the stream. A CI test fails if the committed spec or generated types are stale.
- **Web client: boba web components + TypeScript + plain CSS** (CSS variables, dark theme, grid layout). Tabs: Home (trials, P&L, positions, activity), Trials (one page per candidate), Risk (drawdown, exposure, VaR), Events. Charts are hand-drawn SVG components. Boba's Vite build bundles the client for production, and the server serves the built files, so it is one deployable.
- **Tests.**
    - Server: Python's built-in `unittest` only, including a check that the live, step-by-step engine reproduces the existing batch replay to the cent on the same candles.
    - Client: unit tests with `node --test` on the TypeScript source, as boba does.
    - Web app: Playwright for integration, end-to-end, screenshot and snapshot tests.
- **Hosting.** The agents need an always-on box. They start on a Mac for paper testing and user acceptance testing, then move to a small VPS (about $5 a month). GitHub only builds and tests.

## CI budget

One workflow on `ubuntu-latest`, with npm and pip caches and path filters:

1. Build the containers.
2. Server: `python -m unittest`, plus the spec and types staleness check.
3. Client: typecheck and `node --test`.
4. Build the client, then run the Playwright integration, screenshot and snapshot tests against the server.

This should take a few minutes per push, with no macOS runners at all. The daily data refresh stays in the existing velez-agent paper-trial job until the server does it.

## Strategies to port

The three candidates on forward paper trial in velez-agent, frozen and never refitted. Their engines are vendored, unchanged except for test style, in `vendor/velez_research/` (see its `PROVENANCE.md`).

| Trial id | Engine | What it does | Trial start |
| --- | --- | --- | --- |
| `hourly_5x` | `velez_gate`, 1h bars, 5x | Evolved genome on BTC with flow, funding, cross-asset and slow inputs | 2026-12-02 |
| `trend_1d` | `trend`, 1d bars, 1x | Daily trend plus volatility target, BTC or cash | 2026-12-02 |
| `carry_btc_eth` | `carry` | Long spot, short perp on BTC and ETH, half the capital each | 2026-12-07 |

The NEAT fleet, incubator and VSM views of the Swift app are not ported: they run on synthetic data. A new strategy joins only by being frozen in velez-agent first, then vendored here.

## Data and fixtures

- **Source.** Everything comes from the Binance public archive at `data.binance.vision` (no key): 5m spot klines for BTCUSDT and ETHUSDT, BTCUSDT perp funding, daily spot and perp closes, and hourly premium index for estimating funding before a month's file is published. The archive publishes a day after it ends, so trials are marked once a day, as in velez-agent.
- **Live prices** for the header ticker come from Binance's public WebSocket (`stream.binance.com`) on the Mac. Cloud Claude sessions and CI cannot reach that host (only `data.binance.vision` is allowed), so code that uses it takes an injectable feed, and tests use a fake feed driven from the fixtures.
- **Fixtures.** `fixtures/market/` holds the recorded inputs up to 2026-12-15 (4.7 MB, checksums in `manifest.json`). `fixtures/golden/` holds each candidate's `velez-run/v1` output from those inputs. It is identical to a live-network run on the same day. `tests/test_golden.py` replays them offline in about 3 seconds. `python -I tools/fixtures.py record --cutoff <day>` re-records, then `tools/fixtures.py golden` rebuilds the expected outputs.
- **Contract.** The API and stream are specified in [schema-v0.md](schema-v0.md).

## Repo layout

```
server/              Python package `trading_agents` (FastAPI app, engine adapters, store, feed, scheduler)
  Containerfile  Makefile  config.example.ini  requirements.txt
  tests/             unittest
client/              boba app (web components, TypeScript, plain CSS)
  Containerfile  Makefile  package.json
  src/  tests/ (node --test)  e2e/ (Playwright)
contract/            openapi.json, asyncapi.json, generated client types (committed, checked in CI)
vendor/velez_research/   frozen engines from velez-agent (read-only)
fixtures/market/  fixtures/golden/
tools/               fixtures.py, schema export and type generation scripts
tests/               repo-level tests (golden replay)
docs/                this plan, schema-v0.md
Makefile             top level: `make test`, `make up`, `make fixtures`; CONTAINER ?= container (Apple), CI sets CONTAINER=docker
```

## Work packages

Each package is one thread and one or more PRs. A package starts when the ones it depends on are merged. Every acceptance check is an automated test unless it says otherwise.

| # | Package | Depends on | Can run alongside |
| --- | --- | --- | --- |
| 0 | Foundations | none | none |
| 1 | Contract and stub server | 0 | none |
| 2 | Engine adapter and store | 1 | 3, 5 |
| 3 | Client shell and Home page | 1 | 2, 5 |
| 4 | Live streaming | 2 | 5, 6 |
| 5 | Incremental engine | 1 | 2, 3, 4 |
| 6 | Trials, Risk and Events pages | 3, 4 | 5 |
| 7 | Mac deployment and bots | 4 | 6 |

**0. Foundations.** Repo layout above, Containerfiles (Python 3.15 and Node 26 LTS), Makefiles, `config.example.ini`, AGENTS.md, agentic-uplift setup (below), one CI workflow running the vendored and golden tests.
Done when: `make test` passes in a container on Linux with `CONTAINER=docker` and on macOS with Apple's `container`; the vendored tests and `tests/test_golden.py` run in CI; `node <agentic-uplift>/src/cli.ts verify` passes.

**1. Contract and stub server.** Pydantic models for every object in schema-v0, a FastAPI app serving the endpoints from `fixtures/golden/`, a `/ws` that sends a snapshot and heartbeats, the committed `contract/openapi.json` and `contract/asyncapi.json`, and the TypeScript type generator.
Done when: `GET /api/trials` returns the three trials; `GET /api/trials/{id}/run` equals the golden file byte for byte; regenerating the spec and types gives no diff (CI check); the stream's message models appear in the OpenAPI components.

**2. Engine adapter and store.** Wrap the vendored engines (run each candidate in its own process, as `paper.py` does), store marks, trades and events in SQLite, and refresh from the archive on a schedule (hourly check, mark when a new complete day lands; carry funding re-marked when Binance publishes the month).
Done when: from the fixtures with no network, the stored trials reproduce the golden run files exactly; a second refresh with no new data changes nothing; a refresh with one more day appends exactly one mark per trial; a failed download raises a `data_late` event and keeps the previous marks.

**3. Client shell and Home page.** boba app with the router, a WebSocket client (snapshot, seq gap resync, backoff), and the Home page as in the velez-app-home screenshots in the Trading project files: KPI row, one card per trial with sparkline, P&L, return against BTC, max drawdown and days elapsed, open positions, recent activity, and the "waiting for first day" and "server offline" states. Develop against the WP1 stub.
Done when: unit tests cover money and percent formatting, drawdown and days elapsed (ported from the Swift `PaperTrial` tests); Playwright screenshot tests cover loaded, waiting and offline states in Chromium.

**4. Live streaming.** Server pushes `mark`, `trade`, `trial`, `event`, `status`, `price` and `heartbeat` as in schema-v0; price feed adapter with a real Binance implementation and a fake one for tests.
Done when: an integration test replays the last fixture day into a running server and the client receives the expected `mark` and `trade` messages in order; a forced seq gap makes the client resync; a Playwright test sees a card's equity update without reloading the page.

**5. Incremental engine.** A step-by-step version of each engine that consumes one bar (or one day for carry) at a time and keeps its state in SQLite, so marks no longer need a full replay and intraday state can be shown.
Done when: fed the fixtures bar by bar, each candidate's equity marks and trades equal the golden files to the cent; stopping and restarting halfway gives the same result; the same holds on the synthetic market from `vendor/velez_research/tests/test_research.py`.

**6. Trials, Risk and Events pages.** One page per trial (equity against benchmark chart, trades table, candidate details and caveat), a risk page (drawdown, exposure, fees, estimated funding), and the full event log.
Done when: Playwright screenshot and snapshot tests cover each page with fixture data; charts are SVG components with unit tests for their scales.

**7. Mac deployment and bots.** `make up` runs server and client with Apple's `container` on the Mac, restarts on login, and keeps the SQLite file on the host. Add the scheduled bots below.
Done when: a fresh Mac follows the README from clone to a working site in one command (manual check, recorded in the PR); each bot workflow runs once by `workflow_dispatch`.

## agentic-uplift setup (part of package 0)

1. Copy AGENTS.md from velez-agent and adapt it: Python and TypeScript commands instead of Swift, `unittest` and `node --test` only, keep the backtest and performance integrity rules unchanged.
2. `node <agentic-uplift>/src/cli.ts hooks install`. It installs `pre-commit`, `commit-msg` (issue reference required) and `pre-push`. Point `pre-commit` at `make test-fast` and `pre-push` at `make test`.
3. Add `CODEOWNERS`, a PR template (summary, `Fixes #`, verification, performance claims), and the issue-claim rule (`Picking up as branch ...`).
4. `node <agentic-uplift>/src/cli.ts proof lock --repo .` then `proof attest`, sealing workflows, hooks, `vendor/`, `fixtures/` and every test.
5. Add the Proof Tamper Gate and the weekly audit workflows, copied from velez-agent with pinned action SHAs.
6. `node <agentic-uplift>/src/cli.ts audit --json` has no blockers.

## Scheduled bots

All on `ubuntu-latest`, each under 5 minutes. A bot never pushes to `main`: it pushes to a `bot/<name>` branch and opens a PR, except the data bot, which writes only to the `data` branch.

| Bot | Schedule | What it does |
| --- | --- | --- |
| Paper data | Daily 03:30 UTC | Replays the three trials from the archive with the vendored engines and commits `runs/forward_*.json` to the `data` branch. This is the record of truth if the Mac is off, and the server can import it. |
| Fixture refresh | Monthly, 2nd day | Re-records fixtures with the previous month's end as cutoff and opens a PR with the new golden files. |
| Dependencies | Weekly | Dependabot for pip, npm and GitHub Actions. |
| Uplift audit | Weekly | agentic-uplift audit report as a build artifact. |

## Decisions still open

- **Phone access.** For now the site runs on macOS for UAT only; reaching it from a phone needs either the Mac's LAN address or hosting with a login.
- **Secrets.** Exchange keys come later. The plan is the macOS Keychain on the Mac and the host's secret store on a VPS, never `.ini` files or the repo.
- **GitHub Actions billing.** Every workflow is blocked until the account's spending limit is fixed, so no package can show green CI until then.
