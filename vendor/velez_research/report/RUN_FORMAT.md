# Run file format: `velez-run/v1`

Any strategy run (the real-data gate, the trend design, the forward paper trial, the NEAT
trader, or anything else) can be turned into an investor report by writing one JSON file in
this format and running:

```bash
make report RUNS="path/to/run.json other_run.json"     # writes research/report/site/
```

The report computes profit after fees, estimated tax, net present value, the comparison
with holding BTC, worst drawdown, Sharpe, and the Bayesian probability of a loss and 90%
credible range. **Do not put any of those in the run file.** It only holds what happened.

## Fields

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `schema` | string | yes | Always `"velez-run/v1"`. |
| `strategy` | string | yes | Short display name, e.g. `"velez-agent hourly 5x"`. |
| `description` | string | no | One line on what this run is and how it was chosen. |
| `caveat` | string | no | Later evidence that overrides this window, e.g. a walk-forward result for the same design. Shown as a red banner on the page and above the index table. |
| `config` | object | no | Free-form settings shown in the footer: `bar`, `fee`, `slip`, `lev`, `features`, ... |
| `window` | object | yes | `{"kind": ..., "start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}` |
| `window.kind` | string | yes | `forward` (data after the strategy was frozen), `test` (held out, scored once), `validation` (used to pick), or `train` (used to fit). The report labels each honestly. |
| `start_capital` | number | yes | Use `10000`. |
| `equity` | array | yes | `[["YYYY-MM-DD", value], ...]`: one point per calendar day, mark-to-market at the day's close, **after fees**. The first point is the start date with value `start_capital`. At least 2 points. |
| `benchmark` | object | no | `{"name": "BTC buy-and-hold", "equity": [...]}`, the same shape and the **same dates** as `equity`, starting at `start_capital`. |
| `trades` | array | no | One object per trade (below). Used for the fee total, trade count and win rate. |
| `trials` | integer | no | How many strategies were tried before this one was picked. Shown as a warning on backtest windows. |
| `trade_count` | integer | no | Number of trades when `trades` is left out (e.g. long walk-forward runs). Defaults to `len(trades)`. |
| `selection` | object | no | `{"trials": N, "sharpe_variance": v}`: N is the number of separate designs tried (not genomes), v the variance of their daily Sharpe ratios. When present, the report adds the deflated Sharpe ratio and a selection-adjusted probability of a loss. `research/realdata/gate2.py` fills it from its ledger. |

### Trade object

| Field | Type | Meaning |
| --- | --- | --- |
| `entry_time` | string | ISO 8601 UTC, e.g. `"2026-11-03T14:00:00Z"`. |
| `exit_time` | string or null | `null` while the position is open. |
| `side` | string | `"long"` or `"short"`. |
| `entry_price` | number | Fill price including slippage. |
| `exit_price` | number or null | `null` while open. |
| `notional` | number | Position size in dollars (margin × leverage). |
| `fee` | number | Total fees for the trade in dollars, entry plus exit. |
| `pnl` | number or null | Net profit in dollars after both fees. `null` while open, or for rebalance-style strategies where a single trade has no profit of its own. |

Extra fields are allowed and ignored (the trend design adds `exposure_after`).

## Minimal example

```json
{
  "schema": "velez-run/v1",
  "strategy": "example",
  "window": {"kind": "forward", "start": "2026-12-02", "end": "2026-12-04"},
  "start_capital": 10000,
  "equity": [["2026-12-02", 10000], ["2026-12-03", 10120.5], ["2026-12-04", 10075.0]],
  "benchmark": {"name": "BTC buy-and-hold",
                "equity": [["2026-12-02", 10000], ["2026-12-03", 10210.0], ["2026-12-04", 9980.0]]},
  "trades": [{"entry_time": "2026-12-02T09:00:00Z", "exit_time": "2026-12-03T15:00:00Z", "side": "long",
              "entry_price": 91250.0, "exit_price": 92410.0, "notional": 5000, "fee": 10.0, "pnl": 53.6}],
  "trials": 12000
}
```

Full examples: `examples/test_hourly_5x.json` and `examples/test_trend_1d.json`.

## Producing run files from Python

- Real-data gate genomes: `velez_gate.to_run(genome, T, C, REG, X, a, b, fee, slip, lev, strategy, description, kind, config, trials)`.
  `make realdata-test` writes one automatically for the test window (`results/run_*_test.json`).
- Trend design: `trend_gate.to_run(genome, T, C, a, b, strategy, description, kind, trials)`.
- Forward paper trial: `paper.py run` writes `runs/forward_*.json`.

## How the numbers are computed

- **Return on $10,000** = final equity ÷ first equity × 10,000 − 10,000, after fees.
- **Estimated tax** = tax rate × net gain at the end of the window (0 if a loss). The default 25% matches
  `TradingCostConfig.taxProvisionRate`; change it with `--tax-rate` or `VELEZ_TAX_RATE`. It is a flat estimate, not advice.
- **Net present value** = final value discounted at the cash rate (`--cash-rate`, default 4%/yr) − 10,000.
- **Probability of a loss / 90% credible range**: a Bayesian bootstrap (Rubin 1981) over the window's daily log
  returns. 4,000 Dirichlet-weighted posterior draws, each with a path of the window's length sampled from it.
  This assumes future days resemble the observed days, so it understates regime risk on short windows.
- **Deflated Sharpe ratio** (only with `selection`; Bailey & López de Prado 2014): the probability that the strategy's
  true daily Sharpe beats the best Sharpe that N no-edge designs would show by luck, allowing for skew and fat tails.
  The variance floor is 1/days, the sampling variance of a Sharpe estimate with no edge.
- **Chance of a loss, adjusted for N designs tried** (only with `selection`): the same Bayesian bootstrap after
  subtracting the luck Sharpe × daily volatility from every day's return.
- **Chance it beats holding BTC**: the posterior probability that the strategy's expected daily log return exceeds
  the benchmark's (same bootstrap weights on the daily differences).
