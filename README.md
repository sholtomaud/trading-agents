# trading-agents

The Velez paper-trading agents as a web app: a Python (FastAPI) server runs the frozen strategies on public market data and streams updates over WebSockets to a web-components client built on boba. CI runs on Linux only.

Status: planning. Start with [docs/web-app-plan.md](docs/web-app-plan.md) (work packages and acceptance criteria) and [docs/schema-v0.md](docs/schema-v0.md) (API and stream contract). It started from [sholtomaud/velez-agent](https://github.com/sholtomaud/velez-agent).

## What is here already

- `vendor/velez_research/`: the engines behind the three frozen paper-trial candidates, copied from velez-agent.
- `fixtures/`: recorded market data to 2026-12-15 and the expected output of each candidate.
- `tools/fixtures.py`: re-record fixtures and rebuild the expected outputs.

```bash
python3 -m venv .venv && .venv/bin/pip install -r vendor/velez_research/requirements.txt
.venv/bin/python -m unittest discover -s tests                                   # golden replay, offline
.venv/bin/python -m unittest discover -s vendor/velez_research/carry -p 'test_*.py'
.venv/bin/python vendor/velez_research/tests/test_research.py
```
