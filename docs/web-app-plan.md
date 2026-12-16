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

## Build order

1. Scaffold the server and client (Containerfiles, Makefile, boba app), one Linux CI workflow, and AGENTS.md carrying over velez-agent's rules (TDD, costs always on, no performance claims from synthetic data).
2. Message schema, and a server that loads the existing run files and streams them; build the Home page against it.
3. Live engine: Binance feed plus paper broker for the frozen candidates, tested against the batch replay.
4. Trials, Risk and Events tabs.
5. Deploy to the Mac for UAT, then to a VPS.

## Open questions

- When the site should be reachable from a phone. For now it runs on macOS for UAT only.
