# Simulations of the whole fund

A simulation answers in minutes what paper trading answers in months: how the fund behaves as a system. Agents train, some pass the gate, traders pick strategies, positions open and close, and every month the costs go out. Run it 10, 20 or 100 times and the page shows how many funds stayed open, the typical and worst endings, and how much more money from the owner would have kept them open. Any run can then be replayed at 10x real speed or faster.

**A simulation is not evidence of returns.** Its markets are made up, so nothing it shows may be quoted as a return, an edge or a Sharpe ratio (AGENTS.md, "Backtest and performance integrity"). It tests the machinery and the money needed to keep it going.

There are two kinds:

- **Train once, then simulate thousands** ("Train and simulate"). The agents train on real recorded prices, as they do live. What they found then trades in 1,000 to 20,000 funds, each on its own made-up market. Use it to see whether the fund can pay its costs, and what each floor and each agent adds.
- **Train inside each fund** (up to 200 funds). Every fund trains its own agents while it trades, which is slow. Use it to watch agents learn and trade side by side in a replay.

## Train once, then simulate thousands

1. **Training** (`sims/training.py`). The recorded days since October 2020 are split in order: a warm-up, then 40% to train, 25% to validate and 35% for the final test, and the newest quarter of all the days kept back. The live lab, its gate and its tuning run on the first parts: 120 agents in each room, 40 lessons each (`[sims] agents_per_room`, `generations`). A strategy joins only by passing the live gate. Nothing in the training can read the days kept back.
2. **Funds** (`sims/studies.py`, `engine.trade`). Each fund starts with the strategies that passed, plus the funding carry, and trades a year on a market made by shuffling the days kept back and adding randomness. Floors, traders, risk calls, costs and the closing rule are the live fund's own code. One fund takes about half a second on one processor, so 5,000 take about 15 minutes on three.
3. **The page** (`/simulations/many/<id>`) answers whether the fund is safe, then gives one table: the average fund's starting money, what each floor and each agent made or lost, each cost, and what was left. The averages add up. "Bad luck" and "Good luck" are the amounts 1 fund in 10 fell below or rose above. Any fund can be replayed: it is worked out again from its seed, so replays take no disk space.

### Can the fund pay you?

`sims/pay.py` answers this on the same page, from the same funds, without trading again. A floor's gain in percent doesn't depend on its size, so one simulated fund also shows what the same year would have done to more money. The table has a row for each amount invested and a column for each step of pay, a quarter of your goal apart. A number is the share of funds that could pay that much on the last day.

- Hosting and the other running costs are paid first, every day. The "Hosting" column is the funds whose profit covered them with nobody paid.
- You start on no pay, whatever salary is in Settings.
- Every 30 days, pay goes up one step if the profit kept in the fund covers `[ceo] default_reserve_months` months of the running costs and the new pay. It drops to what the next month allows if the profit runs low. So pay comes out of profit.
- "Typical fund needs" is a year's running costs and pay divided by what the typical (median) fund gained in a year. When the typical fund gains nothing, no amount of money is enough, and the page says so.
- The goal is what you take home, in your own currency. `[pay]` holds the goal, the exchange rate and the income tax: by default Australian resident rates for 2026-27 and the 2% Medicare levy. Employer superannuation and the low-income rules are left out. It is an estimate, not tax advice.
- Large amounts of money would move the prices they trade at. That isn't simulated, so read the rows in the millions with care.

Simulations from before this was added don't have the numbers it needs. Run a new one; the trained agents are used again.

The trained agents are used again by the next simulation while the prices and the lab's rules stay the same, unless you tick "Train new agents".

**"Also let in each room's best agents that failed the final test"** adds, for each room, its best agents by validation score until the room has three. The live fund never does this. It shows what a looser gate would do to the money; it is not a reason to loosen it.

Agents train in groups of 40 so that every processor is used. Each group has its own archive, its own tuning of the validation bar and its part of the room's daily budget of final tests.

The rest of this page is about the second kind, except where it says otherwise.

## In the app

- `/simulations` (under Trainees): start one and open earlier ones.
- `/simulations/many/<id>` and `/simulations/many/<id>/<fund>`: thousands of funds, and one of them replayed.
- `/simulations/<batch>`: progress, then the spread across runs. The best run never stands alone: it is the best of many, so partly luck.
- `/simulations/<batch>/<run>`: the replay. Play, pause, drag to any moment, or jump to the next event. Speeds go from 10x (a year takes 37 days) to 1,000,000x (a year takes about 30 seconds); 100,000x plays a year in 5 minutes. Money moves at each daily close, bitcoin's price every hour and trades at their hour. Nothing between two recorded values is invented, and nothing shows what comes next.

The costs, the salary, the starting money and the lab's rules are the ones in force when the batch starts, from `/ceo/settings`. Without costs a fund can't run out of money to pay them, and the page says so.

## The made-up markets (`sims/market.py`)

1. Recorded hourly prices (spot and futures) and funding for nine coins since October 2020 are the raw material: `[sims] symbols`, `history_start`, `history_end`. They are public Binance archive files, about 70 MB, downloaded once.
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
