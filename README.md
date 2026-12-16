# trading-agents

The Velez paper-trading agents as a web app: a Python (FastAPI) server runs the frozen strategies on public market data and streams updates over WebSockets to a web-components client built on boba. CI runs on Linux only.

Status: in development. Start with [docs/web-app-plan.md](docs/web-app-plan.md) (work packages and acceptance criteria) and [docs/schema-v0.md](docs/schema-v0.md) (API and stream contract). It started from [sholtomaud/velez-agent](https://github.com/sholtomaud/velez-agent). Contributors and agents: read [AGENTS.md](AGENTS.md).

## What is here

- `server/`: the agent server, Python package `trading_agents` (FastAPI), with `unittest` tests.
- `client/`: the web client (boba web components, TypeScript, plain CSS), with `node --test` unit tests and Playwright tests.
- `contract/`: OpenAPI, AsyncAPI and the client's TypeScript types, generated from the server's models.
- `vendor/velez_research/`: the engines behind the three frozen paper-trial candidates, copied from velez-agent.
- `fixtures/`: recorded market data to 2026-12-15 and the expected output of each candidate.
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

Settings come from `server/config.ini` (copy `server/config.example.ini`; it is git-ignored), or the file named by `TRADING_AGENTS_CONFIG`. Never put secrets in it.

The client, with Vite's dev server (Node 26):

```bash
cd client && npm ci && npm run dev
```

The whole app as one image (server plus built client, port 8000):

```bash
make -C server smoke CONTAINER=docker    # builds the runtime image, starts it, fetches /api/trials and /
```

`make up` and `make down` (running the app on a Mac) come in work package 7.

Without containers, for quick iteration only:

```bash
(cd server && ../.venv/bin/python -m unittest discover -s tests -t .)
.venv/bin/python -m unittest discover -s tests                                   # golden replay, offline
.venv/bin/python -m unittest discover -s vendor/velez_research/carry -p 'test_*.py'
.venv/bin/python vendor/velez_research/tests/test_research.py
(cd client && npm run typecheck && npm test)
```
