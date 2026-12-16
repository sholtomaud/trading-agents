#!/usr/bin/env python3
"""Richer free market data for the gate: derivatives positioning, basis and order book depth.

Everything comes from the Binance public archive (no key). Sources that were checked
and are not usable from here: liquidation snapshots (no longer published by Binance),
and on-chain flows / sentiment APIs (not reachable from the research environment).

    python rich_data.py fetch      # into $VELEZ_RESEARCH_DATA (default data/); VELEZ_REFETCH=1 to redo

Market: $VELEZ_SYMBOL (default BTCUSDT). Files written, <sym> in lower case (times are UTC ms):
    <sym>_metrics.npy   t, open_interest, oi_value, top_trader_account_ratio,
                          top_trader_position_ratio, global_account_ratio, taker_buy_sell_ratio   (5m)
    <sym>_premium.npy     t_close, premium_index_close                                            (1h)
    <sym>_depth.npy       t, imbalance_1pct, imbalance_5pct  ((bids - asks) / (bids + asks))     (5m)
"""
import datetime as dt, os, sys
from concurrent.futures import ThreadPoolExecutor
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from velez_gate import DATA, BASE_URL, SYMBOL, _get, _zip_csv, months   # noqa: E402

FUT = f'{BASE_URL}/futures/um'

def _days(start, end):
    d = start
    while d <= end:
        yield d
        d += dt.timedelta(days=1)

def _parallel(urls, parse):
    out = []
    with ThreadPoolExecutor(16) as ex:
        for blob in ex.map(_get, urls):
            if blob:
                out.extend(parse(_zip_csv(blob)))
    return out

def _ms(s):
    return int(dt.datetime.fromisoformat(s).replace(tzinfo=dt.timezone.utc).timestamp() * 1000)

def _metrics(text):
    rows = []
    for line in text.splitlines():
        f = line.split(',')
        if len(f) < 8 or not f[0][:1].isdigit():
            continue
        try:
            rows.append((_ms(f[0]), *(float(x) if x else np.nan for x in f[2:8])))
        except ValueError:
            continue
    return rows

def _premium(text):
    rows = []
    for line in text.splitlines():
        f = line.split(',')
        if f[0].isdigit():
            rows.append((int(f[6]) + 1, float(f[4])))   # stamped at the bar's close
    return rows

def _depth(text):
    snaps = {}
    for line in text.splitlines():
        f = line.split(',')
        if len(f) < 4 or not f[0][:1].isdigit():
            continue
        s = snaps.setdefault(f[0], {})
        s[int(float(f[1]))] = float(f[3])
    rows = []
    for ts, lv in snaps.items():
        def imb(p):
            b = sum(v for k, v in lv.items() if -p <= k < 0); a = sum(v for k, v in lv.items() if 0 < k <= p)
            return (b - a) / (b + a) if b + a > 0 else 0.0
        rows.append((_ms(ts), imb(1), imb(5)))
    rows.sort()
    out, last = [], None   # keep the last snapshot in each 5-minute bucket
    for r in rows:
        k = r[0] // 300_000
        if out and k == last:
            out[-1] = r
        else:
            out.append(r); last = k
    return out

def _save(name, rows):
    a = np.array(sorted(set(rows)))
    np.save(os.path.join(DATA, name), a)
    print(name, len(a), 'rows from', str(np.datetime64(int(a[0, 0]), 'ms')), flush=True)

def fetch(end=None):
    os.makedirs(DATA, exist_ok=True)
    end = end or dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)
    days = list(_days(dt.date(2020, 1, 1), end))
    sym = SYMBOL; s = sym.lower()
    def todo(name):
        return os.environ.get('VELEZ_REFETCH') == '1' or not os.path.exists(os.path.join(DATA, name))
    if todo(f'{s}_metrics.npy'):
        _save(f'{s}_metrics.npy', _parallel([f'{FUT}/daily/metrics/{sym}/{sym}-metrics-{d}.zip' for d in days], _metrics))
    if todo(f'{s}_premium.npy'):
        _save(f'{s}_premium.npy', _parallel([f'{FUT}/monthly/premiumIndexKlines/{sym}/1h/{sym}-1h-{y}-{mo:02d}.zip'
                                             for y, mo in months((2020, 1))], _premium))
    if todo(f'{s}_depth.npy'):   # the archive has order book depth from 2023 only
        _save(f'{s}_depth.npy', _parallel([f'{FUT}/daily/bookDepth/{sym}/{sym}-bookDepth-{d}.zip'
                                           for d in days if d >= dt.date(2023, 1, 1)], _depth))

# ----------------------------------------------------------------------------- features

RICH = ('oi', 'positioning', 'basis', 'depth')
_s = SYMBOL.lower()
FILES = dict(oi=f'{_s}_metrics.npy', positioning=f'{_s}_metrics.npy', basis=f'{_s}_premium.npy', depth=f'{_s}_depth.npy')

def _asof(src_t, t):
    """Index of the last source row stamped at or before each bar's open (no lookahead)."""
    return np.searchsorted(src_t, t, side='right') - 1

def _roll_z(x, w):
    """z-score of each value against the trailing w values (itself included); past data only."""
    c1 = np.cumsum(np.r_[0, x]); c2 = np.cumsum(np.r_[0, x * x])
    i = np.arange(len(x)); j = np.maximum(0, i - w + 1); n = i - j + 1
    m = (c1[i + 1] - c1[j]) / n; v = (c2[i + 1] - c2[j]) / n - m * m
    return np.where((n >= 5) & (v > 1e-18), (x - m) / np.sqrt(np.maximum(v, 1e-18)), 0.0)

def first_valid(names):
    """First timestamp at which every requested rich source has data."""
    ts = [int(np.load(os.path.join(DATA, FILES[n]), mmap_mode='r')[0, 0]) for n in names if n in FILES]
    return max(ts) if ts else None

def build(t, day, names):
    """Rich inputs aligned to bar open times t (day = bars per day), each roughly in [-1, 1]."""
    cols, labels = [], []
    def put(x, label):
        cols.append(np.clip(np.nan_to_num(x), -1, 1)); labels.append(label)
    if 'oi' in names or 'positioning' in names:
        M = np.load(os.path.join(DATA, FILES['oi'])); M = M[np.nan_to_num(M[:, 1]) > 0]
        i = _asof(M[:, 0], t); ok = i >= 0; i = np.maximum(i, 0)
        if 'oi' in names:
            oi = np.log(M[:, 1]); h = 12; d = 288
            ch1 = np.r_[np.zeros(h), oi[h:] - oi[:-h]]; ch24 = np.r_[np.zeros(d), oi[d:] - oi[:-d]]
            put(np.where(ok, ch1[i] * 20, 0), 'oi_change_1h')
            put(np.where(ok, ch24[i] * 5, 0), 'oi_change_1d')
            put(np.where(ok, _roll_z(oi, 288 * 7)[i] / 2, 0), 'oi_vs_7d')
        if 'positioning' in names:
            for col, label in ((4, 'top_trader_long_short'), (5, 'global_long_short'), (6, 'taker_buy_sell')):
                x = np.log(np.maximum(np.nan_to_num(M[:, col], nan=1.0), 1e-6))
                put(np.where(ok, _roll_z(x, 288 * 7)[i] / 2, 0), label + '_z7d')
    if 'basis' in names:
        P = np.load(os.path.join(DATA, FILES['basis']))
        i = _asof(P[:, 0], t); ok = i >= 0; i = np.maximum(i, 0)
        put(np.where(ok, P[i, 1] / 0.001, 0), 'basis_1h')
        put(np.where(ok, np.convolve(P[:, 1], np.ones(24) / 24, 'full')[:len(P)][i] / 0.0007, 0), 'basis_1d')
    if 'depth' in names:
        D = np.load(os.path.join(DATA, FILES['depth']))
        i = _asof(D[:, 0], t); ok = (i >= 0) & (t - D[np.maximum(i, 0), 0] < 3_600_000); i = np.maximum(i, 0)
        put(np.where(ok, D[i, 1] * 2, 0), 'book_imbalance_1pct')
        put(np.where(ok, D[i, 2] * 2, 0), 'book_imbalance_5pct')
    return cols, labels

if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'fetch':
        fetch()
    else:
        print(__doc__)
