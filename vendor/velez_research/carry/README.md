# Funding carry (long spot, short perpetual)

Every directional design in this repo (velez gate v1 and v2 at 5m/1h/1d, every feature set,
the 1d trend design, the NEAT candle trader, alt momentum and the BTC risk layer) failed its
out-of-sample gate after fees. This study tests the one well-known crypto return that does not
need a price forecast: **funding carry**. Hold a coin spot and short the same amount on the
USD-M perpetual. Price moves cancel; the short collects the funding that leveraged longs pay.

## Data and costs

`carry_data.py` downloads daily spot and perp closes and every funding print for 26 liquid
coins from the public Binance archive, Jan 2020 to the last full month. Costs are Binance
VIP0 taker fees (spot 0.10%, perp 0.05%) plus slippage on each leg (0.02% BTC/ETH, 0.05%
alts), charged on every change of notional. Basis drift between spot and perp is in the P&L.

## Result (real data, walk-forward, Mar 2021 to Nov 2026)

Every 90 days the walk-forward picks one of 160 settings (lookback, number of coins, entry
threshold, rebalance) on the previous 365 days only, then trades the next 90 days.

| Design | Total | CAGR | Max drawdown | Notes |
| --- | --- | --- | --- | --- |
| Walk-forward rotation, half capital as notional | +29.2% | 4.6% | 1.5% | all 160 settings positive over the window; with costs doubled +23.2%, 94% positive |
| Frozen BTC+ETH always on, full capital as notional | +63.9% | 9.0% | 0.8% | no fitted parameters; picked after seeing the table, so treat as validation |
| BTC buy-and-hold, same window | +32.1% | 4.9% | 76.6% | |

Year by year, BTC+ETH at full notional: 2021 +40%, 2022 +2%, 2023 +8%, 2024 +13%, 2025 +5%,
2026 (to Nov) +2.6%. **The yield follows leverage demand.** It is large in bull markets and
close to the cash rate in quiet ones, which is where it sits now. Picking coins and settings
by recent funding did not beat simply holding BTC and ETH.

What these numbers leave out: exchange risk (the whole position sits on one venue), and
liquidation risk if the margin mode does not let spot holdings back the short (portfolio
margin does; with separate wallets, keep half the capital as perp margin and the return halves).

## Paper trial

`candidates/carry_btc_eth.json` is frozen from 2026-12-07. `paper_carry.py run` replays it
daily from public data (stateless, like `research/realdata/paper.py`) and the Paper trial
report workflow adds it to the investor report. Funding for the current month is estimated
from the hourly premium index until Binance publishes the month's file.

    make carry-test      # offline checks: causality, funding sign, costs, market neutrality
    make carry-report    # download, walk-forward, report in research/carry/site/
