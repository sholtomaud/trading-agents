# Vendored from velez-agent

Copied from [sholtomaud/velez-agent](https://github.com/sholtomaud/velez-agent) `research/` at commit
`2c980d8` (2026-12-15). These are the engines behind the three frozen paper-trial candidates. Treat them as
read-only reference code: the server wraps them, and the live engine must reproduce their output.

| Path here | Source | Notes |
| --- | --- | --- |
| `realdata/velez_gate.py` | `research/realdata/velez_gate.py` | Hourly NEAT-style genome engine (`engine: velez_gate`), Binance archive download helpers |
| `realdata/trend_gate.py` | `research/realdata/trend_gate.py` | Daily trend + volatility target engine (`engine: trend`) |
| `realdata/rich_data.py`, `realdata/gate2.py` | same | Not used by the frozen candidates; kept because `tests/test_research.py` imports them |
| `realdata/paper.py` | same | Forward paper trial: `fetch`, `run`, `one` |
| `realdata/candidates/*.json` | same | Frozen `hourly_5x` and `trend_1d` |
| `carry/carry.py`, `carry/carry_data.py`, `carry/paper_carry.py` | `research/carry/` | Funding carry engine and its forward trial (`engine: carry`) |
| `carry/candidates/carry_btc_eth.json` | same | Frozen BTC+ETH carry |
| `carry/test_carry.py` | same | **Changed:** bare test functions wrapped in a `unittest.TestCase` (this repo uses `unittest` only) |
| `report/velez_report.py`, `report/RUN_FORMAT.md`, `report/examples/` | `research/report/` | Investor report and the `velez-run/v1` format the API reuses |
| `tests/test_research.py` | `research/tests/` | Unchanged |
| `requirements.txt` | `research/realdata/requirements.txt` | numpy, numba |

Run the vendored tests from the repo root:

```bash
python -m unittest discover -s vendor/velez_research/carry -p 'test_*.py'
python vendor/velez_research/tests/test_research.py
```

Only data from `https://data.binance.vision` is downloaded (no API key).
