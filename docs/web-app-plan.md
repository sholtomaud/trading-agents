# Trading Agents app: stack and plan

Dec 16, 2026. Living copy: https://claude.ai/artifact/2ETSreHXiqJYG1reiqbavo

## What the app does today

VelezUI is a SwiftUI client with six tabs: Home, Pipeline, Production Floor, Incubator, Management and Events.

- **Home** (the newest, PR 182) shows the forward paper trials: equity sparkline, P&L, return vs benchmark, max drawdown, open positions and recent activity. Its data is the `forward_*.json` files (velez-run/v1, documented in `research/report/RUN_FORMAT.md`) that the daily Linux paper-trial workflow writes, plus the frozen candidate definitions.
- **The other five tabs** are live views of VelezServer, the Swift daemon (NEAT fleet, incubator, VSM/Beer indices, Kelly, VaR, events). They read a WebSocket on `ws://127.0.0.1:8766` and a `/snapshot` HTTP endpoint on 8767.

The Swift engine itself uses Accelerate, Network, Security and OSLog, so it is macOS-only. The website replaces the UI, not the engine.

## Proposed architecture: full web, agents on a server

A new repo with three parts, all running on Linux: an agent server, a browser client, and a shared message schema between them. Paper trading only, no exchange keys, but the app will support exchange keys when we migrate to production.
- **setup** all apps are built with Containerfiles using latest LTS runtimes of nodejs/py. a Makefile accompanies the containerfile and defaults to teh apple container cli for running containers.
- we always try to minimise 3rd party libs because they are insecure. unless they are indusrty standard and supported by large companies or foundations with regular patching cycles.
- we only use web components native vanilla browser code and we use the boba framework https://github.com/sholtomaud/boba/
- also use agents to develop code so we use the https://github.com/sholtomaud/agentic-uplift/ to try and maintain working CICD standards.
- bots need to always update the repo on a regular schedule 
- **Agent server: Python 3.15, FastAPI + uvicorn, asyncio.** It pulls live Binance public data (REST plus its WebSocket kline streams), steps each frozen candidate through a paper broker with full fees, stores state in SQLite, and streams to browsers on `/ws`. It reuses the existing `research/realdata/paper.py` and carry code (numpy, numba) rather than porting them. Python, not Node or Swift, because the only strategies with real-data evidence are already Python; the Swift NEAT fleet runs on synthetic data, which AGENTS.md says is not evidence.
- **Streaming protocol.** On connect the server sends a full snapshot, then small deltas (tick, fill, equity mark, lifecycle event), the same pattern as the app's DaemonMessage. The client reconnects with backoff and resyncs from a fresh snapshot.
- **Shared schema.** FastAPI publishes an OpenAPI 3.1 spec at \`/openapi.json\`, with browsable docs at \`/docs\` (Swagger UI) and \`/redoc\`, all generated from the Pydantic models. openapi-typescript turns that spec into the client's TypeScript types. OpenAPI does not describe WebSocket messages, so the stream's message models are also listed in the spec's components (and an AsyncAPI file is generated for the stream). A CI test fails if the committed spec or generated types are stale.
- **Web client: Vite + TypeScript + Preact + plain CSS** (CSS variables, dark theme, grid layout, no CSS framework). Tabs: Home (trials, P&L, positions, activity), Trials (one page per candidate), Risk (drawdown, exposure, VaR), Events. Charts as SVG, or uPlot for long series. The server serves the built client, so it is one deployable.
- **Tests.** pytest for the server, including a check that the live, step-by-step engine reproduces the existing batch replay to the cent on the same candles. Vitest for the client, Playwright with headless Chromium for screenshots.
- **Hosting.** The agents need an always-on box: a small VPS (about $5 a month) but initially on a Mac for paper testinsg. GitHub only builds and tests.

## CI budget

One workflow on `ubuntu-latest`: install, typecheck, unit tests, build, Playwright smoke test, with npm cache and path filters. Roughly 2 to 3 minutes per push. The daily data refresh stays in the existing paper-trial job. No macOS runners at all.

the repo needs full screenshot and snapshot and unit and integration testing using playwright for web app, and native unittest and for python testing any config uses ini files which py reads natively.

## Build order

1. Create the repo; scaffold server and client; one Linux CI workflow; AGENTS.md carrying over velez-agent's rules (TDD, costs always on, no performance claims from synthetic data).
2. Message schema, and a server that loads the existing run files and streams them; build the Home page against it.
3. Live engine: Binance feed plus paper broker for the frozen candidates, tested against the batch replay.
4. Trials, Risk and Events tabs.
5. Deploy to the chosen host.

## Open questions for you
- Whether the site should be reachable from your phone (needs hosting) or just run locally with `npm run dev`. at the start just doing UAT on maco os.
