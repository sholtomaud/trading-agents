#!/usr/bin/env python3
"""Forward paper trial of the frozen funding-carry candidates in candidates/.

Each run downloads daily spot and perp closes and funding for every day since the trial
start and replays the hedged position (long spot, short perp, notional fixed per coin).
Stateless and reproducible, like research/realdata/paper.py.

Funding: the archive publishes funding monthly. For days whose month is not out yet, each
8-hour print is estimated from the hourly premium index with Binance's formula
    F = P + clamp(0.01% - P, -0.05%, +0.05%)      P = mean premium over the 8 hours
(checked on ETH Oct-Nov 2026: mean 0.23 vs 0.30 bp per print, correlation 0.70). The real
prints replace the estimates when the month's file appears.

    python paper_carry.py run --out runs/          # one velez-run/v1 file per candidate
    python carry.py --run-file results/            # the walk-forward backtest as a run file
"""
import argparse, datetime as dt, glob, json, os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import carry_data as D
import carry as C

CANDIDATES = os.environ.get('VELEZ_CARRY_CANDIDATES', os.path.join(HERE, 'candidates'))
INTEREST, CLAMP = 0.0001, 0.0005

def _daily_close(market, sym, day):
    path = 'spot' if market == 'spot' else 'futures/um'
    b = D._get(f'{D.BASE}/{path}/daily/klines/{sym}/1d/{sym}-1d-{day.isoformat()}.zip')
    if not b: return None
    for line in D._csv(b).splitlines():
        f = line.split(',')
        if f[0].isdigit(): return float(f[4])
    return None

def estimate_funding(premium_rows, t_ms):
    """Funding print at time t_ms from hourly premium-index rows (open_ms, open, close)."""
    m = (premium_rows[:, 0] >= t_ms - 8 * 3_600_000) & (premium_rows[:, 0] < t_ms)
    if not m.any(): return None
    p = float(((premium_rows[m, 1] + premium_rows[m, 2]) / 2).mean())
    return p + float(np.clip(INTEREST - p, -CLAMP, CLAMP))

def _premium_rows(sym, day):
    b = D._get(f'{D.BASE}/futures/um/daily/premiumIndexKlines/{sym}/1h/{sym}-1h-{day.isoformat()}.zip')
    rows = []
    if b:
        for line in D._csv(b).splitlines():
            f = line.split(',')
            if f[0].isdigit():
                t = int(f[0]); t = t // 1000 if t > 10**14 else t
                rows.append((t, float(f[1]), float(f[4])))
    return rows

def daily_funding(sym, days):
    """{day: (sum of funding settled that day, estimated?)} for each day in days."""
    out = {}
    months = sorted({(d.year, d.month) for d in days})
    actual = D._funding(sym, months)
    have = {(dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc).date()) for t in actual}
    prem = []
    for d in days:
        if d in have:
            out[d] = (sum(r for t, r in actual.items()
                          if dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc).date() == d), False)
            continue
        prem += _premium_rows(sym, d - dt.timedelta(days=1)) if not prem else []
        prem += _premium_rows(sym, d)
        rows = np.array(sorted(set(prem)))
        base = int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000)
        tot = 0.0
        for h in (0, 8, 16):
            e = estimate_funding(rows, base + h * 3_600_000) if len(rows) else None
            tot += e or 0.0
        out[d] = (tot, True)
    return out

def replay(cand, today=None, fetcher=None):
    """Returns a velez-run/v1 dict for one candidate. fetcher(coin, days) -> dict of series (tests)."""
    start = dt.date.fromisoformat(cand['trial_start'])
    today = today or dt.datetime.now(dt.timezone.utc).date()
    days = [start + dt.timedelta(days=i) for i in range((today - start).days)]   # complete days only
    prev = start - dt.timedelta(days=1)
    coins = cand['coins']; npc = float(cand['notional_per_coin'])
    series = {}
    for c in coins:
        if fetcher:
            series[c] = fetcher(c, [prev] + days)
            continue
        sym = c + 'USDT'
        s = {'spot': {}, 'perp': {}, 'fund': daily_funding(sym, days)}
        for d in [prev] + days:
            s['spot'][d] = _daily_close('spot', sym, d); s['perp'][d] = _daily_close('perp', sym, d)
        series[c] = s
    # keep the days every leg has published
    good = [d for d in days if all(series[c]['spot'].get(d) and series[c]['perp'].get(d) for c in coins)]
    days = []
    for d in good:          # stop at the first gap: never skip a day
        if days and (d - days[-1]).days != 1: break
        if not days and d != start: break
        days.append(d)
    cap = 10_000.0
    cost = dict(zip(coins, C.cost_per_notional(coins)))
    eq = cap; equity = [[prev.isoformat(), cap]]
    btc0 = series['BTC']['spot'][prev] if 'BTC' in series else None
    bench = [[prev.isoformat(), cap]] if btc0 else None
    trades, fees, est_days = [], 0.0, 0
    entry_fee = sum(npc * cap * cost[c] for c in coins)
    for c in coins:
        trades.append(dict(entry_time=f'{prev.isoformat()}T23:59:00Z', exit_time=None, side='long spot / short perp',
                           entry_price=series[c]['spot'][prev], exit_price=None, notional=npc * cap,
                           fee=round(npc * cap * cost[c] * 2, 2), pnl=None))
    eq -= entry_fee; fees += entry_fee
    last = {c: (series[c]['spot'][prev], series[c]['perp'][prev]) for c in coins}
    for d in days:
        pnl = 0.0
        for c in coins:
            s0, p0 = last[c]; s1, p1 = series[c]['spot'][d], series[c]['perp'][d]
            f, est = series[c]['fund'].get(d, (0.0, True))
            est_days += est
            n = npc * cap
            pnl += n * ((s1 / s0 - 1) - (p1 / p0 - 1)) + n * f
            last[c] = (s1, p1)
        eq += pnl
        equity.append([d.isoformat(), round(float(eq), 2)])
        if bench is not None:
            bench.append([d.isoformat(), round(float(cap * series['BTC']['spot'][d] / btc0), 2)])
    end = days[-1] if days else prev
    run = dict(schema='velez-run/v1', strategy=cand['name'],
               description='Forward paper trial: long spot / short perp on ' + ', '.join(coins) +
                           ', fixed notional, frozen ' + cand['trial_start'] + '. Only data after the freeze. ' + cand.get('why', ''),
               config=dict(engine='carry', coins=coins, notional_per_coin=npc, spot_fee=C.SPOT_FEE, perp_fee=C.PERP_FEE,
                           slip_major=C.SLIP_MAJOR, slip_alt=C.SLIP_ALT,
                           estimated_funding_prints=int(est_days) * 3),
               window=dict(kind='forward', start=prev.isoformat(), end=end.isoformat()),
               start_capital=cap, equity=equity, trades=trades, trials=1)
    if cand.get('caveat'): run['caveat'] = cand['caveat']
    if bench: run['benchmark'] = dict(name='BTC buy-and-hold', equity=bench)
    return run

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['run'])
    ap.add_argument('--out', default=os.path.join(HERE, 'runs'))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    for p in sorted(glob.glob(os.path.join(CANDIDATES, '*.json'))):
        cand = json.load(open(p))
        run = replay(cand)
        if len(run['equity']) < 2:
            print(f"{cand['name']}: no complete day since {cand['trial_start']} yet, nothing written")
            continue
        dest = os.path.join(a.out, 'forward_' + os.path.basename(p))
        json.dump(run, open(dest, 'w'))
        print(f"{cand['name']}: {run['window']['start']} to {run['window']['end']}, equity {run['equity'][-1][1]:,.2f} -> {dest}")

if __name__ == '__main__':
    main()
