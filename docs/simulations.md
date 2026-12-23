# Simulations of the whole fund

A simulation answers in minutes what paper trading answers in months: how the fund behaves as a system. Agents train, some pass the gate, traders pick strategies, positions open and close, and every month the costs go out. Run it 10, 20 or 100 times and the page shows how many funds stayed open, the typical and worst endings, and how much more money from the owner would have kept them open. Any run can then be replayed at 10x real speed or faster.

**A simulation is not evidence of returns.** Its markets are made up, so nothing it shows may be quoted as a return, an edge or a Sharpe ratio (AGENTS.md, "Backtest and performance integrity"). It tests the machinery and the money needed to keep it going.

## In the app

- `/simulations` (under Trainees): start a batch and open earlier ones.
- `/simulations/<batch>`: progress, then the spread across runs. The best run never stands alone: it is the best of many, so partly luck.
- `/simulations/<batch>/<run>`: the replay. Play, pause, drag to any moment, or jump to the next event. Speeds go from 10x (a year takes 37 days) to 1,000,000x (a year takes about 30 seconds); 100,000x plays a year in 5 minutes. Money moves at each daily close, bitcoin's price every hour and trades at their hour. Nothing between two recorded values is invented, and nothing shows what comes next.

The costs, the salary, the starting money and the lab's rules are the ones in force when the batch starts, from `/ceo/settings`. Without costs a fund can't run out of money to pay them, and the page says so.

## The made-up markets (`sims/market.py`)

1. Recorded hourly prices (spot and futures) and funding for nine coins since 2022 are the raw material: `[sims] symbols`, `history_start`, `history_end`. They are public Binance archive files, about 50 MB, downloaded once.
2. Each run sets aside a random stretch, 30% of the recorded days, for trading. The days before trading starts, on which agents train, are drawn from the other 70%. No agent ever trains on a day the fund trades.
3. Days are drawn in blocks of about 20, all coins together, so what happens inside a day, across coins and over a few weeks stays as recorded.
4. Randomness goes on top: a random walk for each coin, sized as a share of that coin's own volatility (25% by default). It moves spot and futures alike. The same setting makes each block a little calmer or wilder.

## The fund inside a run (`sims/engine.py`)

It is the live code, not a second model of it: the lab's rooms (`lab/rooms.py`), its gate, the gate tuning (`pool.py`), the traders, floors and risk calls (`fund.py`) and the costs (`ceo/treasury.py`). A strategy is judged by the same vendored or lab engine over a whole window at once, which is why a year takes about two minutes on one processor.

What differs from the live fund, on purpose:

| | Live | Simulation |
|---|---|---|
| Agents | 120 a room, a generation every 2 minutes | 6 a room by default, a generation a week |
| Training window | 2 years | 1 year |
| Starting strategies | three | the funding carry only: the other two were fitted to the recorded market, so they would look better here than they are |
| Minute-bar room | yes | no: there are no made-up bars under an hour |
| A graduate's results | from the end of the test window | from the day it graduated |
| Directives | applied | not applied |
| AI budget | as spent | charged in full every month |

With far fewer agents than the live lab, a simulated lab finds fewer strategies. Raise "Agents per room" to search more; the time grows with it.

A fund closes at the first daily close at which it holds less than `[ceo] close_reserve_months` months of costs, the same rule as the runway forecast. "Money you would add" is the extra starting money that would have kept at least 9 runs in 10 open to the last day.

## Kept apart from the live fund

Batches live in their own file (`[sims] db`, by default `sims.sqlite3` in the data directory) and run on their own worker processes, which shrink when the computer is busy. Nothing in the live fund reads them, and a strategy found in a simulation never joins it. The same seed and settings give the same runs.

It runs on the processor. The work is many small sequential backtests, which a graphics card would not speed up.
