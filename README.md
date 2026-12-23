# trading-agents

The Velez paper-trading agents as a web app: a Python (FastAPI) server runs the frozen strategies on public market data and streams updates over WebSockets to a web-components client built on boba. CI runs on Linux only.

Status: in development. Start with [docs/web-app-plan.md](docs/web-app-plan.md) (work packages and acceptance criteria) and [docs/schema-v0.md](docs/schema-v0.md) (API and stream contract). It started from [sholtomaud/velez-agent](https://github.com/sholtomaud/velez-agent). Contributors and agents: read [AGENTS.md](AGENTS.md).

## What is here

- `server/`: the agent server, Python package `trading_agents` (FastAPI), with `unittest` tests.
- `client/`: the web client (boba web components, TypeScript, plain CSS), with `node --test` unit tests and Playwright tests.
- `contract/`: OpenAPI, AsyncAPI and the client's TypeScript types, generated from the server's models.
- `vendor/velez_research/`: the engines behind the three frozen paper-trial candidates, copied from velez-agent.
- `fixtures/`: recorded market data to 2026-12-15 and the expected output of each candidate.
- [docs/simulations.md](docs/simulations.md): the whole fund run many times on made-up markets at full compute speed, and replayed (`/simulations` in the app).
- `tools/`: `fixtures.py` (re-record fixtures, rebuild expected outputs) and `contract.py` (regenerate `contract/`).

## Test

Everything builds and runs in containers. The Makefiles default to Apple's `container` CLI (macOS); on Linux use Docker:

```bash
make test                     # macOS, Apple `container`
make test CONTAINER=docker    # Linux and CI
```

| Target | What it does |
| --- | --- |
| `make test` | Golden replay, vendored engine tests, server tests, contract check, client typecheck and unit tests, Playwright against the server |
| `make test-fast` | Server unit tests and client typecheck and unit tests only |
| `make hooks` | Turns on the git hooks in `.githooks/`: pre-commit runs `make test-fast`, pre-push runs `make test`, commit-msg requires an issue reference |
| `make contract` | Regenerates `contract/` from the server's models |
| `make fixtures CUTOFF=YYYY-MM-DD` | Re-records fixtures and rebuilds the golden outputs (network) |
| `make images` | Builds every image |
| `make help` | Lists every target |

Pass `BUILD_FLAGS=...` and `RUN_FLAGS=...` through to every build and run, for example `BUILD_FLAGS=--network=host RUN_FLAGS=--network=host` behind a proxy. With the hooks on Linux, `export CONTAINER=docker` first.

## Run locally

The server, in a virtual environment (Python 3.15):

```bash
python3 -m venv .venv && .venv/bin/pip install -r server/requirements-dev.txt
cd server && ../.venv/bin/python -m trading_agents      # http://127.0.0.1:8000, API docs at /docs
```

Costs, risk limits, alert thresholds, the assistant and the lab are set in the app, under CEO, Settings (`/ceo/settings`). The rest comes from `server/config.ini` (copy `server/config.example.ini`; it is git-ignored), or the file named by `TRADING_AGENTS_CONFIG`. Never put secrets in it.

The client, with Vite's dev server (Node 26):

```bash
cd client && npm ci && npm run dev
```

The whole app as one image (server plus built client, port 8000):

```bash
make -C server smoke CONTAINER=docker    # builds the runtime image, starts it, fetches /api/trials and /
```

To keep it running on a Mac, see [Run it on a Mac](#run-it-on-a-mac).

Without containers, for quick iteration only:

```bash
(cd server && ../.venv/bin/python -m unittest discover -s tests -t .)
.venv/bin/python -m unittest discover -s tests                                   # golden replay, offline
.venv/bin/python -m unittest discover -s vendor/velez_research/carry -p 'test_*.py'
.venv/bin/python vendor/velez_research/tests/test_research.py
(cd client && npm run typecheck && npm test)
```

## Run it on a Mac

Needs an Apple silicon Mac (Apple recommends macOS 26 for `container`), Apple's [`container`](https://github.com/apple/container) CLI (installed from its release package) and the Xcode command line tools (for `make`, `git` and `python3`). Then, from a fresh clone:

```bash
git clone https://github.com/sholtomaud/trading-agents && cd trading-agents
make up                       # http://127.0.0.1:8000
```

`make up` starts the `container` services (`container system start`), builds the runtime image (server plus built client), and runs it detached as `trading-agents`, published on `127.0.0.1:8000` only. The first build takes a few minutes; later ones use the cache. Run `make up` again after `git pull` to rebuild and restart.

The app replays the three frozen paper trials from the public Binance archive (data.binance.vision) into a SQLite store, checks for a new complete day every hour, and streams live prices from Binance's public sockets to the page about once a second, with an estimate of what the open positions have gained or lost since the last daily mark. Between those daily marks every strategy trades on paper at its own pace (every hour, every 4 hours, every day) as its bars close: see "Trading now" on a strategy's page. No keys are needed: it is paper trading only.

| | |
| --- | --- |
| Settings | `server/config.ini`, written from [`deploy/config.mac.ini`](deploy/config.mac.ini) by the first `make up` and never overwritten. Edit it for ports, folders and data, then `make up`; what you save in the app (CEO, Settings) wins over it and is kept in `var/ceo.sqlite3`. It is git-ignored; never put secrets in it. |
| Data | `var/` in the clone, mounted into the container: `var/trading_agents.sqlite3` (the store), `var/desk.sqlite3` (trades as they happened) and `var/downloads/` (archive files). It survives `make down`, rebuilds and reboots. Delete `var/` to replay from scratch. |
| Status | `make status` shows the container and asks `/api/health`. |
| Logs | `make logs` follows the server's log. |
| Stop | `make down` stops and removes the container; the data stays. |
| Start at login | `make install-agent` installs a launchd agent (`~/Library/LaunchAgents/com.trading-agents.plist`, rendered from [`deploy/com.trading-agents.plist`](deploy/com.trading-agents.plist)) that runs `make up` at every login; its log is `~/Library/Logs/trading-agents/agent.log`. `make uninstall-agent` removes it. |

Docker works too: `make up CONTAINER=docker` (add `BUILD_FLAGS=--network=host` behind a proxy). Set `PORT=8080` to publish on another port.

Phone access is still an open decision ([plan](docs/web-app-plan.md#decisions-still-open)): the site is for UAT on the Mac itself. To try it from a phone on the same network you would have to publish it on the Mac's LAN address, which `make up` deliberately does not do.

### Scheduled bots

| Workflow | When | What |
| --- | --- | --- |
| [`paper-data.yml`](.github/workflows/paper-data.yml) | Daily 03:30 UTC | Replays the three trials from the archive and commits `runs/forward_*.json` to the `data` branch, the record when the Mac is off |
| [`fixture-refresh.yml`](.github/workflows/fixture-refresh.yml) | Monthly, on the 2nd | Re-records fixtures to the end of the previous month and opens a pull request from `bot/fixture-refresh` (sealed files: a maintainer reviews and re-seals) |
| [`dependabot.yml`](.github/dependabot.yml) | Weekly | pip (`server/`), npm (`client/`) and GitHub Actions updates |
| [`uplift.yml`](.github/workflows/uplift.yml) | Weekly | agentic-uplift audit, uploaded as the `agentic-uplift-report` artifact |

Each can also be run by hand (`workflow_dispatch`). No bot pushes to `main`.
