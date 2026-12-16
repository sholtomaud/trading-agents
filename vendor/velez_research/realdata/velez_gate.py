#!/usr/bin/env python3
"""Real-data walk-forward gate for velez-agent strategies.

Ports the live AgentSimulator trading rules (10 base inputs, MarketSignalProcessor
default regime labels, long/short, 5x leverage, fee per side on notional, stop-loss,
timeout and regime-flip exits, network-driven sizing) and evolves a network on a
training window only. The final genome is chosen on a validation window and scored
once on an untouched test window, next to buy-and-hold and random genomes.

Extra input sets can be switched on with --features to test whether new data adds
an edge. Every input set goes through the same splits, costs, search budget and gate.

Usage:
    python velez_gate.py fetch                      # download Binance public data
    python velez_gate.py run --features base        # the current agent's inputs
    python velez_gate.py run --features base,flow   # + taker order flow
    python velez_gate.py run --features all

Data: https://data.binance.vision (public archive, no key needed).
"""
import argparse, io, json, os, sys, time, urllib.request, zipfile
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get('VELEZ_RESEARCH_DATA', os.path.join(HERE, 'data'))
OUT = os.environ.get('VELEZ_RESEARCH_OUT', os.path.join(HERE, 'results'))
BASE_URL = 'https://data.binance.vision/data'
# Bar size: 5m (default), 1h or 1d, from VELEZ_BAR. DAY = bars per day.
BAR = os.environ.get('VELEZ_BAR', '5m')
PER = {'5m': 1, '1h': 12, '1d': 288}[BAR]
DAY = 288 // PER
# Market: any Binance spot pair with a USD-M perpetual (funding, rich data). VELEZ_CROSS is the
# reference market for the 'cross' inputs. Defaults keep every earlier result reproducible.
SYMBOL = os.environ.get('VELEZ_SYMBOL', 'BTCUSDT').upper()
CROSS = os.environ.get('VELEZ_CROSS', 'ETHUSDT').upper()

# Gate: every condition must hold on the untouched test window.
GATE = dict(min_test_sharpe=1.0, min_test_trades=30, must_beat_buy_and_hold=True)

# ----------------------------------------------------------------------------- fetch

def months(start=(2020, 1), end=None):
    import datetime
    end = end or (datetime.date.today().year, datetime.date.today().month)
    y, m = start
    while (y, m) < end:
        yield y, m
        m += 1
        if m > 12: y, m = y + 1, 1

def _get(url):
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            return r.read()
    except Exception:
        return None

def _zip_csv(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return zf.read(zf.namelist()[0]).decode()

def fetch():
    os.makedirs(DATA, exist_ok=True)
    for sym in dict.fromkeys((SYMBOL, CROSS)):
        rows = []
        for y, m in months():
            blob = _get(f'{BASE_URL}/spot/monthly/klines/{sym}/5m/{sym}-5m-{y}-{m:02d}.zip')
            if blob is None:
                continue
            for line in _zip_csv(blob).splitlines():
                f = line.split(',')
                if not f[0].isdigit():
                    continue
                t = int(f[0]); t = t // 1000 if t > 10**14 else t   # 2025+ files use microseconds
                rows.append((t, float(f[1]), float(f[2]), float(f[3]), float(f[4]), float(f[5]), float(f[9])))
            print(f'{sym} {y}-{m:02d}', flush=True)
        a = np.array(sorted(set(rows)))
        np.save(os.path.join(DATA, f'{sym.lower()}_5m.npy'), a)   # t,o,h,l,c,volume,taker_buy_volume
        print(sym, len(a), 'bars')
    rows = []
    for y, m in months():
        blob = _get(f'{BASE_URL}/futures/um/monthly/fundingRate/{SYMBOL}/{SYMBOL}-fundingRate-{y}-{m:02d}.zip')
        if blob is None:
            continue
        for line in _zip_csv(blob).splitlines():
            f = line.split(',')
            if f[0].isdigit():
                rows.append((int(f[0]), float(f[-1])))
    a = np.array(sorted(set(rows)))
    np.save(os.path.join(DATA, f'{SYMBOL.lower()}_funding.npy'), a)
    print('funding', len(a), 'prints')

# ----------------------------------------------------------------------------- features

def resample(a, k):
    # t,o,h,l,c,volume,taker_buy_volume -> k-bar bars aligned to whole periods
    if k == 1:
        return a
    period = 300_000 * k
    g = (a[:, 0] // period).astype(np.int64)
    starts = np.r_[0, np.nonzero(np.diff(g))[0] + 1]
    ends = np.r_[starts[1:], len(a)]
    return np.column_stack([a[starts, 0], a[starts, 1], np.maximum.reduceat(a[:, 2], starts),
                            np.minimum.reduceat(a[:, 3], starts), a[ends - 1, 4],
                            np.add.reduceat(a[:, 5], starts), np.add.reduceat(a[:, 6], starts)])

def load(sym=None):
    sym = (sym or SYMBOL).lower()
    return resample(np.load(os.path.join(DATA, f'{sym}_5m.npy')), PER)

def build_features(btc, names):
    """Extra inputs, each scaled to roughly [-1, 1], aligned to BTC bars, using only past data."""
    t, c, v, tb = btc[:, 0], btc[:, 4], btc[:, 5], btc[:, 6]
    cols, labels = [], []
    def ema(x, span):
        out = np.empty_like(x); a = 2 / (span + 1); s = x[0]
        for i, xi in enumerate(x):
            s = a * xi + (1 - a) * s; out[i] = s
        return out
    if 'flow' in names:
        ratio = np.where(v > 0, tb / np.maximum(v, 1e-12), 0.5)          # taker-buy share of volume
        cols.append(np.clip((ratio - 0.5) * 4, -1, 1)); labels.append('taker_buy_share_bar')
        cols.append(np.clip((ema(ratio, max(12 // PER, 1)) - 0.5) * 8, -1, 1)); labels.append('taker_buy_share_1h')
        lv = np.log1p(v); z = (lv - ema(lv, DAY)) / 1.0
        cols.append(np.clip(z / 2, -1, 1)); labels.append('volume_vs_1d')
    if 'funding' in names:
        f = np.load(os.path.join(DATA, f'{SYMBOL.lower()}_funding.npy'))
        idx = np.searchsorted(f[:, 0], t, side='right') - 1               # last settled print only
        rate = np.where(idx >= 0, f[np.maximum(idx, 0), 1], 0.0)
        cols.append(np.clip(rate / 0.0005, -1, 1)); labels.append('funding_last')
        cum = np.convolve(f[:, 1], np.ones(9), 'full')[:len(f)]          # ~3 days of 8h prints
        crate = np.where(idx >= 0, cum[np.maximum(idx, 0)], 0.0)
        cols.append(np.clip(crate / 0.003, -1, 1)); labels.append('funding_3d')
    if 'cross' in names:
        eth = load(CROSS)
        j = np.searchsorted(eth[:, 0], t, side='right') - 1
        ec = eth[np.maximum(j, 0), 4]
        def mom(x, k):
            out = np.zeros_like(x); out[k:] = x[k:] / x[:-k] - 1; return out
        cols.append(np.clip(mom(ec, max(12 // PER, 1)) * 20, -1, 1)); labels.append('eth_ret_1h')
        cols.append(np.clip(mom(ec, DAY) * 5, -1, 1)); labels.append('eth_ret_1d')
        ratio = ec / c
        cols.append(np.clip(mom(ratio, DAY) * 10, -1, 1)); labels.append('ethbtc_ret_1d')
    if 'slow' in names:
        def mom(x, k):
            out = np.zeros_like(x); out[k:] = x[k:] / x[:-k] - 1; return out
        cols.append(np.clip(mom(c, DAY) * 5, -1, 1)); labels.append('btc_ret_1d')
        cols.append(np.clip(mom(c, DAY * 7) * 2, -1, 1)); labels.append('btc_ret_7d')
        cols.append(np.clip(mom(c, DAY * 30), -1, 1)); labels.append('btc_ret_30d')
    rich = [n for n in names if n in ('oi', 'positioning', 'basis', 'depth')]
    if rich:   # derivatives positioning, basis and order book depth (rich_data.py)
        from rich_data import build as rich_build
        rc, rl = rich_build(t, DAY, rich); cols += rc; labels += rl
    X = np.stack(cols, 1) if cols else np.zeros((len(c), 0))
    return np.ascontiguousarray(X), labels

# ----------------------------------------------------------------------------- simulator
from numba import njit, prange

@njit
def regimes(o, h, l, c):
    # MarketSignalProcessor default genome. 0 ranging 1 up 2 down 3 breakout 4 volatile 5 calm
    n = len(c); out = np.zeros(n, np.int8)
    trend, rng_t, bm, lb, vw, dec = 0.005, 0.002, 2.0, 8, 0.3, 0.85
    mom = 0.0
    for i in range(n):
        tr = (c[i] - c[i-1]) / max(c[i-1], 1.0) if i >= 1 else 0.0
        mom = mom * dec + tr * (1 - dec)
        j = i - (lb - 1)
        lbr = (c[i] - c[j]) / c[j] if j >= 0 else tr
        rg = (h[i] - l[i]) / o[i]
        bl = lbr * (1 - vw) + mom * vw
        bt = trend * bm
        if rg > bt * 1.5: r = 4
        elif abs(bl) > bt: r = 3
        elif bl > trend: r = 1
        elif bl < -trend: r = 2
        elif abs(bl) < rng_t: r = 5
        else: r = 0
        out[i] = r
    return out

NB, NH, NOUT, NPARAM = 10, 8, 3, 4
LO = np.array([0.05, 0.05, 0.003, 5.0]); HI = np.array([0.95, 0.95, 0.10, 300.0])

def genome_len(nx):
    nin = NB + nx
    return nin * NH + NH * NOUT + NPARAM

@njit
def _sim(g, c, reg, X, a, b, fee, slip, lev, log):
    nx = X.shape[1]; nin = NB + nx; nw = nin * NH + NH * NOUT
    p = g[nw:]
    et = LO[0] + (HI[0]-LO[0]) / (1 + np.exp(-p[0]))
    xt = LO[1] + (HI[1]-LO[1]) / (1 + np.exp(-p[1]))
    sl = LO[2] + (HI[2]-LO[2]) / (1 + np.exp(-p[2]))
    to = int(LO[3] + (HI[3]-LO[3]) / (1 + np.exp(-p[3])))
    cap = 10000.0; port = cap
    side = 0; op = 0.0; notional = 0.0; held = 0
    trades = 0; wins = 0; feesum = 0.0
    eq = np.empty((b - a) // DAY + 2); di = 0
    # trade log: entry_t, exit_t, side, entry_price, exit_price, notional, fees, pnl (net)
    tl = np.full((b - a if log else 1, 8), np.nan); efee = 0.0
    x = np.zeros(nin); hid = np.zeros(NH); out = np.zeros(NOUT)
    for t in range(a, b):
        price = c[t]
        if side != 0: held += 1
        r = reg[t]
        upnl = (price - op) / op * side if side != 0 else 0.0
        x[0] = 1.0
        x[1] = min(1.0, max(-1.0, price / c[t-3] - 1))
        x[2] = min(1.0, max(-1.0, price / c[t-10] - 1))
        x[3] = 1.0 if r == 1 else 0.0
        x[4] = 1.0 if r == 2 else 0.0
        x[5] = 1.0 if r == 0 else 0.0
        x[6] = 1.0 if r == 3 else 0.0
        x[7] = 1.0 if side != 0 else 0.0
        x[8] = min(1.0, max(-1.0, port / cap - 1))
        x[9] = min(1.0, max(-1.0, upnl))
        for k in range(nx): x[NB + k] = X[t, k]
        for k in range(NH):
            s = 0.0
            for i in range(nin): s += g[i * NH + k] * x[i]
            hid[k] = np.tanh(s)
        base = nin * NH
        for m in range(NOUT):
            s = 0.0
            for k in range(NH): s += g[base + k * NOUT + m] * hid[k]
            out[m] = np.tanh(s)
        if side == 0:
            s = 0
            if out[0] > et: s = 1
            elif out[0] < -et: s = -1
            if s != 0 and port > 10:
                size = 1 / (1 + np.exp(-out[2])) * 0.40 + 0.05
                side = s; op = price * (1 + slip * s); held = 0
                notional = port * size * lev
                f = notional * fee; port -= f; feesum += f; trades += 1
                efee = f
                if log:
                    tl[trades - 1, 0] = t; tl[trades - 1, 2] = s; tl[trades - 1, 3] = op; tl[trades - 1, 5] = notional
        else:
            if out[1] > xt or upnl < -sl or held >= to or (side == 1 and r == 2) or (side == -1 and r == 1):
                fill = price * (1 - slip * side)
                net = notional * (fill - op) / op * side - notional * fee
                port += net; feesum += notional * fee
                if net > 0: wins += 1
                if log:
                    tl[trades - 1, 1] = t; tl[trades - 1, 4] = fill
                    tl[trades - 1, 6] = efee + notional * fee; tl[trades - 1, 7] = net - efee
                side = 0; notional = 0.0
                if port <= 0: port = 0.0
        if (t - a) % DAY == DAY - 1:
            m_ = port + (notional * (price - op) / op * side if side != 0 else 0.0)
            eq[di] = max(m_, 0.0); di += 1
    m_ = port + (notional * (c[b-1] - op) / op * side if side != 0 else 0.0)
    eq[di] = max(m_, 0.0); di += 1
    return eq[:di], trades, wins, feesum, tl[:trades] if log else tl[:0]

@njit
def run(g, c, reg, X, a, b, fee, slip, lev):
    eq, n, w, f, _ = _sim(g, c, reg, X, a, b, fee, slip, lev, False)
    return eq, n, w, f

@njit
def sharpe(eq):
    n = len(eq)
    if n < 3: return 0.0
    rs = np.empty(n - 1)
    for i in range(1, n):
        rs[i-1] = eq[i] / eq[i-1] - 1 if eq[i-1] > 0 else -1.0
    sd = rs.std()
    return 0.0 if sd == 0 else rs.mean() / sd * np.sqrt(365.0)

@njit(parallel=True)
def fitness_pop(pop, c, reg, X, a, b, fee, slip, lev):
    P = pop.shape[0]; fit = np.empty(P)
    for i in prange(P):
        eq, n, w, _ = run(pop[i], c, reg, X, a, b, fee, slip, lev)
        s = sharpe(eq)
        if n == 0: s = -0.5
        elif n >= 5 and s > 0: s = s * min(1.0, (w / n) / 0.40)   # velez win-rate gate factor
        fit[i] = s
    return fit

def stats(eq, n, w, fees):
    yrs = (len(eq) - 1) / 365
    return dict(sharpe=round(float(sharpe(eq)), 2), total_return=round(float(eq[-1] / eq[0] - 1), 3),
                cagr=round(float((eq[-1] / eq[0]) ** (1 / yrs) - 1), 3) if eq[-1] > 0 else -1.0,
                max_dd=round(float(1 - (eq / np.maximum.accumulate(eq)).min()), 3),
                trades=int(n), win_rate=round(w / n, 3) if n else None, fees_paid=round(float(fees), 0))

# ----------------------------------------------------------------------------- experiment

def feature_names(features):
    names = [f for f in features.split(',') if f and f != 'base']
    if 'all' in names:
        names = ['flow', 'funding', 'cross', 'slow'] + [n for n in names if n != 'all']
    if 'rich' in names:
        names = [n for n in names if n != 'rich'] + ['oi', 'positioning', 'basis', 'depth']
    return names

def prepare(features, btc=None):
    """Arrays the simulator needs: times, closes, regimes, extra inputs, labels, first usable bar."""
    btc = load() if btc is None else btc
    T, O, H, L, C = (np.ascontiguousarray(btc[:, i]) for i in range(5))
    names = feature_names(features)
    X, labels = build_features(btc, names)
    REG = regimes(O, H, L, C)
    start = DAY * 30 + 20 if 'slow' in names else max(20, DAY * 30 if 'cross' in names else 20)
    rich = [n for n in names if n in ('oi', 'positioning', 'basis', 'depth')]
    if rich:   # begin a week after the newest rich source starts, so its rolling scales have warmed up
        from rich_data import first_valid
        start = max(start, int(np.searchsorted(T, first_valid(rich))) + DAY * 7)
    return T, C, REG, X, labels, start

def iso_day(ms):
    return str(np.datetime64(int(ms), 'ms'))[:10]

def to_run(genome, T, C, REG, X, a, b, fee, slip, lev, strategy, description, window_kind, config, trials=None):
    """Simulate one genome on bars [a, b) and return a velez-run/v1 dict (see research/report/RUN_FORMAT.md)."""
    g = np.asarray(genome, dtype=np.float64)
    eq, n, w, f, tl = _sim(g, C, REG, X, a, b, fee, slip, lev, True)
    cap = 10000.0
    # eq[i] marks the close of day i (bar a + (i+1)*DAY - 1); the last point marks bar b-1
    idx = [min(a + (i + 1) * DAY - 1, b - 1) for i in range(len(eq) - 1)] + [b - 1]
    dates = [iso_day(T[a])] + [iso_day(T[i]) for i in idx]
    equity = [[dates[0], cap]] + [[d, round(float(v), 2)] for d, v in zip(dates[1:], eq)]
    bh = [[dates[0], cap]] + [[iso_day(T[i]), round(cap * float(C[i] / C[a]), 2)] for i in idx]
    # keep one point per date (the last mark of a date wins)
    def dedup(pts):
        out = {}
        for d, v in pts: out[d] = v
        return [[d, v] for d, v in out.items()]
    iso_t = lambda i: str(np.datetime64(int(T[int(i)]), 'ms'))[:19] + 'Z'
    trades = []
    for r in tl:
        open_ = np.isnan(r[1])
        trades.append(dict(entry_time=iso_t(r[0]), exit_time=None if open_ else iso_t(r[1]),
                           side='long' if r[2] > 0 else 'short', entry_price=round(float(r[3]), 2),
                           exit_price=None if open_ else round(float(r[4]), 2), notional=round(float(r[5]), 2),
                           fee=round(float(r[6]), 2) if not open_ else round(float(r[5] * fee), 2),
                           pnl=None if open_ else round(float(r[7]), 2)))
    return {'schema': 'velez-run/v1', 'strategy': strategy, 'description': description,
            'config': dict(config, fee=fee, slip=slip, lev=lev, bar=BAR),
            'window': {'kind': window_kind, 'start': dates[0], 'end': dates[-1]},
            'start_capital': cap, 'equity': dedup(equity),
            'benchmark': {'name': 'BTC buy-and-hold', 'equity': dedup(bh)},
            'trades': trades, 'trials': trials}

def run_gate(features, pop_size, gens, seeds, fee, slip, lev):
    btc = load()
    T, C, REG, X, labels, start = prepare(features, btc)
    N = len(C)
    splits = dict(train=(start, int(N * 0.6)), val=(int(N * 0.6), int(N * 0.8)), test=(int(N * 0.8), N))
    iso = lambda i: str(np.datetime64(int(T[i]), 'ms'))[:10]
    GL = genome_len(X.shape[1])
    t0 = time.time(); elites = []; history = []
    for seed in range(seeds):
        rng = np.random.default_rng(seed)
        # NEAT-style: extra inputs start unconnected (zero weights), so every input set starts
        # from exactly the same population as `base`; evolution connects them only if they help.
        basepop = rng.normal(0, 1, (pop_size, genome_len(0)))
        pop = np.insert(basepop, [NB * NH] * (X.shape[1] * NH), 0.0, axis=1)
        for gen in range(gens):
            fit = fitness_pop(pop, C, REG, X, *splits['train'], fee, slip, lev)
            order = np.argsort(-fit)
            elites.append(pop[order[:5]].copy())
            history.append([seed, gen, float(fit[order[0]]), float(np.median(fit))])
            ne = max(2, pop_size // 10)
            kids = [pop[i].copy() for i in order[:ne]]
            while len(kids) < pop_size:
                i, j = rng.integers(0, pop_size, 2); p1 = pop[i] if fit[i] > fit[j] else pop[j]
                i, j = rng.integers(0, pop_size, 2); p2 = pop[i] if fit[i] > fit[j] else pop[j]
                k = np.where(rng.random(GL) < 0.5, p1, p2)
                kids.append(k + (rng.random(GL) < 0.15) * rng.normal(0, 0.3, GL))
            pop = np.array(kids)
            print(f'[{features}] seed {seed} gen {gen} train best {fit[order[0]]:.2f}', flush=True)
    cands = np.concatenate(elites)
    vfit = fitness_pop(cands, C, REG, X, *splits['val'], fee, slip, lev)
    best = cands[int(np.argmax(vfit))]
    res = dict(features=features, bar=BAR, inputs=labels, splits={k: (iso(a), iso(b - 1)) for k, (a, b) in splits.items()},
               config=dict(pop=pop_size, gens=gens, seeds=seeds, fee=fee, slip=slip, lev=lev),
               trials=pop_size * gens * seeds, candidates=len(cands))
    for k, (a, b) in splits.items():
        eq, n, w, f = run(best, C, REG, X, a, b, fee, slip, lev)
        s = stats(eq, n, w, f)
        bh = C[a:b:DAY].copy(); bh = np.append(bh, C[b-1])
        s['buy_and_hold'] = stats(bh / bh[0] * 10000, 1, int(C[b-1] > C[a]), 20)
        res[k] = s
    a, b = splits['test']
    rng = np.random.default_rng(999)
    rnd = [run(g, C, REG, X, a, b, fee, slip, lev) for g in rng.normal(0, 1, (300, GL))]
    rsh = np.array([sharpe(e) if n else 0.0 for e, n, _, _ in rnd])
    res['random_genomes_test_sharpe'] = dict(median=round(float(np.median(rsh)), 2), p95=round(float(np.percentile(rsh, 95)), 2))
    te = res['test']
    checks = dict(sharpe=te['sharpe'] >= GATE['min_test_sharpe'], trades=te['trades'] >= GATE['min_test_trades'],
                  beats_buy_and_hold=te['total_return'] > te['buy_and_hold']['total_return'])
    res['gate'] = dict(criteria=GATE, checks=checks, passed=all(checks.values()))
    res['history'] = history
    res['genome'] = [float(v) for v in best]
    res['minutes'] = round((time.time() - t0) / 60, 1)
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, f"gate_{features.replace(',', '+')}_{BAR}_x{lev:g}.json")
    json.dump(res, open(path, 'w'), indent=1)
    name = f"velez-agent {features} {BAR} x{lev:g}"
    run_file = os.path.join(OUT, f"run_{features.replace(',', '+')}_{BAR}_x{lev:g}_test.json")
    json.dump(to_run(best, T, C, REG, X, a, b, fee, slip, lev, name,
                     'Genome chosen on validation, scored once on the untouched test window.', 'test',
                     dict(features=features, splits=res['splits']), res['trials']), open(run_file, 'w'))
    print(f'run file for the report: {run_file}')
    summary = {k: res[k] for k in ('features', 'inputs', 'splits', 'trials', 'train', 'val', 'test', 'random_genomes_test_sharpe', 'gate')}
    print(json.dumps(summary, indent=1))
    print(('PASS' if res['gate']['passed'] else 'FAIL') + f' — {features} — written to {path}')
    return res

if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('fetch')
    r = sub.add_parser('run')
    r.add_argument('--features', default='base', help='base | comma list of flow,funding,cross,slow,oi,positioning,basis,depth | all | rich')
    r.add_argument('--pop', type=int, default=150)
    r.add_argument('--gens', type=int, default=40)
    r.add_argument('--seeds', type=int, default=2)
    r.add_argument('--fee', type=float, default=0.001, help='fee per side on notional (live default 0.001)')
    r.add_argument('--slip', type=float, default=0.0)
    r.add_argument('--lev', type=float, default=5.0)
    a = ap.parse_args()
    if a.cmd == 'fetch':
        fetch()
    else:
        res = run_gate(a.features, a.pop, a.gens, a.seeds, a.fee, a.slip, a.lev)
        sys.exit(0)
