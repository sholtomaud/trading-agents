#!/usr/bin/env python3
"""Download what the funding-carry study needs from the public Binance archive.

For each coin: daily spot candles, daily USD-M perpetual candles and every funding print.
Saved as one panel (carry_panel.npz) aligned on UTC days:

    close_spot[d, i], close_perp[d, i], qvol_perp[d, i]  (quote volume, USDT)
    funding[d, i]   sum of the funding rates settled during day d (a short perp RECEIVES this)
    nprints[d, i]   how many funding prints landed that day (0 = not listed yet)

    python carry_data.py                       # default universe, 2020-01 to last full month
"""
import argparse, concurrent.futures as cf, datetime as dt, io, os, urllib.request, zipfile
import numpy as np

BASE = 'https://data.binance.vision/data'
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get('VELEZ_CARRY_DATA', os.path.join(HERE, 'data'))
UNIVERSE = ('BTC ETH BNB SOL XRP DOGE ADA AVAX LINK LTC DOT TRX BCH NEAR UNI ATOM ETC FIL '
            'APT ARB OP SUI MATIC XLM AAVE INJ').split()

def _get(url):
    for _ in range(3):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
        except Exception:
            pass
    return None

def _csv(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return zf.read(zf.namelist()[0]).decode()

def months(start, end):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        m += 1
        if m > 12: y, m = y + 1, 1

def _klines(path_fmt, ym):
    out = {}
    for y, m in ym:
        b = _get(path_fmt.format(y=y, m=m))
        blobs = [b] if b else []
        recent = (y, m) >= ((dt.date.today().replace(day=1) - dt.timedelta(days=40)).year,
                            (dt.date.today().replace(day=1) - dt.timedelta(days=40)).month)
        if not b and recent:   # month not published yet (spot lags futures): use the daily files
            daily = path_fmt.replace('/monthly/', '/daily/').replace('{y}-{m:02d}', '{d}')
            d = dt.date(y, m, 1)
            while d.month == m and d < dt.datetime.now(dt.timezone.utc).date():
                bd = _get(daily.format(d=d.isoformat()))
                if bd: blobs.append(bd)
                d += dt.timedelta(days=1)
        for line in (l for blob in blobs for l in _csv(blob).splitlines()):
            f = line.split(',')
            if not f[0].isdigit(): continue
            t = int(f[0]); t = t // 1000 if t > 10**14 else t
            out[t // 86_400_000] = (float(f[4]), float(f[7]))   # close, quote volume
    return out

def _funding(sym, ym):
    out = {}
    for y, m in ym:
        b = _get(f'{BASE}/futures/um/monthly/fundingRate/{sym}/{sym}-fundingRate-{y}-{m:02d}.zip')
        if not b: continue
        for line in _csv(b).splitlines():
            f = line.split(',')
            if f[0].isdigit():
                out[int(f[0])] = float(f[-1])
    return out

def fetch_coin(coin, ym):
    sym = coin + 'USDT'
    spot = _klines(BASE + '/spot/monthly/klines/' + sym + '/1d/' + sym + '-1d-{y}-{m:02d}.zip', ym)
    perp = _klines(BASE + '/futures/um/monthly/klines/' + sym + '/1d/' + sym + '-1d-{y}-{m:02d}.zip', ym)
    fund = _funding(sym, ym)
    print(f'{coin}: spot {len(spot)} perp {len(perp)} funding {len(fund)}', flush=True)
    return coin, spot, perp, fund

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--start', default='2020-01-01')
    p.add_argument('--end', default=None, help='last month to fetch (default: last full month)')
    p.add_argument('--coins', default=' '.join(UNIVERSE))
    p.add_argument('--out', default=os.path.join(DATA, 'carry_panel.npz'))
    a = p.parse_args()
    start = dt.date.fromisoformat(a.start)
    today = dt.datetime.now(dt.timezone.utc).date()
    end = dt.date.fromisoformat(a.end) if a.end else (today.replace(day=1) - dt.timedelta(days=1))
    ym = list(months(start, end))
    coins = a.coins.split()
    with cf.ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda c: fetch_coin(c, ym), coins))
    d0 = (dt.datetime(start.year, start.month, 1, tzinfo=dt.timezone.utc).timestamp()) // 86400
    d1 = (dt.datetime(end.year, end.month, end.day, tzinfo=dt.timezone.utc).timestamp()) // 86400
    days = np.arange(int(d0), int(d1) + 1)
    n, k = len(days), len(coins)
    cs, cp, qv = (np.full((n, k), np.nan) for _ in range(3))
    fu, npr = np.zeros((n, k)), np.zeros((n, k))
    idx = {d: j for j, d in enumerate(days)}
    for i, (coin, spot, perp, fund) in enumerate(res):
        for d, (c, _) in spot.items():
            if d in idx: cs[idx[d], i] = c
        for d, (c, q) in perp.items():
            if d in idx: cp[idx[d], i] = c; qv[idx[d], i] = q
        for t, r in fund.items():
            d = t // 86_400_000
            if d in idx: fu[idx[d], i] += r; npr[idx[d], i] += 1
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    np.savez_compressed(a.out, days=days, coins=np.array(coins), close_spot=cs, close_perp=cp,
                        qvol_perp=qv, funding=fu, nprints=npr)
    print('saved', a.out, n, 'days x', k, 'coins')

if __name__ == '__main__':
    main()
