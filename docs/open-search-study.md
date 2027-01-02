# Can agents find a style that makes money?

Agents were given no style and had to find one: how often to trade (1 minute to 1 day bars), how long to hold (1 bar to 6 months), long, short or hedged, which coins, which signals, what size and what stop. This page says what they found on recorded Binance prices. It is the evidence behind the `explorer` family (`server/trading_agents/lab/methods/explorer.py`) and the final test's rule on luck (`[lab] gate_max_luck`).

**Answer: no agent found a way to predict prices that held up on months it had not seen. What they kept finding was the funding hedge the fund already has.**

## How it was tested

- **Prices.** Every USDT perpetual Binance has listed, dead ones included. Each month agents may trade the 30 most traded coins of the month before. Bars under an hour use the 8 most traded coins at the start of each half-year.
- **Costs.** The lab's: 0.10% fee and 0.02% slippage on each side of each leg, plus real funding. A hedge pays them twice.
- **Unseen months.** For each half-year from January 2022 to December 2026, agents trained on earlier prices, were chosen on the six months before it, and then traded the half-year once. The ten half-years are joined into one five-year record. With no agent worth choosing, the money stays in cash.
- **Agents tried.** Three training designs of 9,120 agents each, 27,360 in all. Each design was written before its own results were seen, but after some or all of the results of the one before. Repeats with another random start were stopped early and are not in the table: the third design's lost 12.9% over its first five half-years, and the second's chose nobody in its first two. The third design left out 1-minute bars.

The study has its own engine, in Python, kept outside this repository. It fills at the next bar's open, where the lab fills at the close.

## What the chosen agents made on unseen months, 2022 to 2026

| | Agents chosen | Total | A year | Sharpe | Worst drop |
|---|---|---|---|---|---|
| 1. Trained on 18 months, best growth wins | 30 | −25.7% | −5.8% | −0.35 | 44.2% |
| 2. The same, but a win must be 3 standard errors above nothing | 16 | −8.5% | −1.8% | −0.75 | 10.6% |
| 3. Trained on everything since April 2020, 2 standard errors, holds up to 6 months | 25 | −34.6% | −8.1% | −0.85 | 43.7% |
| Hold bitcoin | | +28.9% | +5.3% | 0.35 | 66.9% |
| Hedge bitcoin and ether all the time (no training) | | +35.3% | +6.2% | 10.2 | |

- **Fees are not the only problem.** With no fees at all the three designs still lost 15.0%, 6.1% and 25.6%.
- **Fast trading did not survive training.** Agents could hold for a minute. No chosen agent held for less than an hour on average.
- **In design 3, 22 of the 25 chosen agents were hedges**: hold the coin, short its perpetual, collect funding. On their own they made 10.2% in five years. That slice was picked after seeing the results, so it describes what happened and proves nothing. The other 3 lost 41% in one half-year.
- **The always-on hedge** made 2.2% in 2022, 8.3% in 2023, 13.3% in 2024, 5.1% in 2025 and 2.7% in 2026. It was already known to work before this study (velez-agent, `research/carry`), so it is not a new find. Its steady daily marks leave out the risk of the exchange failing.

## The 10% a day rule

Put 10% of the money in each day and be out by the close, with $200,000, 2022 to 2026:

| | Before costs, a year | Costs, a year | After costs, a year |
|---|---|---|---|
| Buy bitcoin each day | +$3,570 | $17,520 | −$13,950 |
| Follow yesterday's direction | +$1,355 | $17,520 | −$16,165 |
| Buy yesterday's strongest coin | −$11,906 | $17,520 | −$29,426 |

These are three simple readings of the rule. Velez's own entries are not in them, and no published source for the rule was found.

## Puts

There are no option prices to train on. Binance's public archive has five months of them, from 2023. It does have an index of the volatility that bitcoin options are priced at. From that index, a one-month put bought every month from July 2023 would have lost about 2% of the amount protected each month (40 months, standard error 1%). This is an estimate from a formula and not from real quotes.

## What changed in the app

- **Explorers.** One room of them trains next to the others (`[lab] explorer_rooms`), with the same costs, windows and final test. A hedged one trades on the market-neutral floor.
- **Luck.** A strategy with no edge has roughly a 1 in 7 chance of a Sharpe ratio of 1 over 14 months, so testing enough of them lets some through. The final test now works out the chance that the best of all the candidates tested so far would look this good with no edge, and refuses more than 10%. Fewer strategies will pass.
