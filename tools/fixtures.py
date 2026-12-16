#!/usr/bin/env python3
"""Recorded market data and golden outputs for the frozen paper-trial candidates.

The fixtures freeze the inputs that the vendored velez-agent engines read, so the batch
replay (and later the live, step-by-step engine) can be checked offline and to the cent.

    python -I tools/fixtures.py record --cutoff 2026-12-15   # network: data.binance.vision only
    python -I tools/fixtures.py golden                       # rebuild fixtures/golden/ from fixtures/market/

`record` needs the network; `golden` and the tests do not.

Files (cutoff = the last complete UTC day in the data):
    fixtures/market/velez_5m.npz     btc, eth: 5m bars (t_ms, open, high, low, close, volume, taker_buy_volume)
                                     funding: BTCUSDT perp funding prints (t_ms, rate)
    fixtures/market/carry_series.json  per coin: daily spot and perp closes, daily funding (sum, estimated?)
    fixtures/market/manifest.json    cutoff, row counts, first/last times, sha256 of each file
    fixtures/golden/forward_*.json   velez-run/v1 output of each candidate replayed on the files above
"""
import argparse, datetime as dt, glob, hashlib, json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR = os.path.join(ROOT, 'vendor', 'velez_research')
MARKET = os.path.join(ROOT, 'fixtures', 'market')
GOLDEN = os.path.join(ROOT, 'fixtures', 'golden')
DAY_MS = 86_400_000


def _sha(path):
    return hashlib.sha256(open(path, 'rb').read()).hexdigest()


def _carry_module():
    sys.path.insert(0, os.path.join(VENDOR, 'carry'))
    import paper_carry
    return paper_carry


def record(cutoff):
    import numpy as np
    end_ms = int(dt.datetime(cutoff.year, cutoff.month, cutoff.day, tzinfo=dt.timezone.utc).timestamp() * 1000) + DAY_MS
    os.makedirs(MARKET, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, VELEZ_PAPER_DATA=tmp)
        subprocess.run([sys.executable, '-I', os.path.join(VENDOR, 'realdata', 'paper.py'), 'fetch'], check=True, env=env)
        arrays = {}
        for key, name in (('btc', 'btcusdt_5m.npy'), ('eth', 'ethusdt_5m.npy'), ('funding', 'btcusdt_funding.npy')):
            a = np.load(os.path.join(tmp, name))
            arrays[key] = a[a[:, 0] < end_ms]
    for key in ('btc', 'eth'):
        last = int(arrays[key][-1, 0])
        if last != end_ms - 300_000:
            sys.exit(f'{key}: last bar {last} is not 23:55 on {cutoff}; pick an earlier cutoff')
    np.savez_compressed(os.path.join(MARKET, 'velez_5m.npz'), **arrays)

    PC = _carry_module()
    today = cutoff + dt.timedelta(days=1)
    series = {}
    for path in sorted(glob.glob(os.path.join(VENDOR, 'carry', 'candidates', '*.json'))):
        cand = json.load(open(path))
        start = dt.date.fromisoformat(cand['trial_start'])
        days = [start + dt.timedelta(days=i) for i in range((today - start).days)]
        for coin in cand['coins']:
            if coin in series:
                continue
            sym = coin + 'USDT'
            first = start - dt.timedelta(days=1)
            fund = PC.daily_funding(sym, days)
            s = {'spot': {}, 'perp': {}, 'fund': {d.isoformat(): [v, est] for d, (v, est) in fund.items()}}
            for d in [first] + days:
                s['spot'][d.isoformat()] = PC._daily_close('spot', sym, d)
                s['perp'][d.isoformat()] = PC._daily_close('perp', sym, d)
            series[coin] = s
    json.dump(dict(cutoff=cutoff.isoformat(), series=series), open(os.path.join(MARKET, 'carry_series.json'), 'w'), indent=1)

    manifest = dict(cutoff=cutoff.isoformat(), source='https://data.binance.vision/data',
                    recorded_at=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
                    arrays={k: dict(rows=int(len(v)), first_ms=int(v[0, 0]), last_ms=int(v[-1, 0])) for k, v in arrays.items()},
                    sha256={f: _sha(os.path.join(MARKET, f)) for f in ('velez_5m.npz', 'carry_series.json')})
    json.dump(manifest, open(os.path.join(MARKET, 'manifest.json'), 'w'), indent=1)
    print('recorded', json.dumps(manifest['arrays']))


def replay_all(out):
    """Replay every frozen candidate on the recorded fixtures; returns {file name: run dict}."""
    import numpy as np
    os.makedirs(out, exist_ok=True)
    cutoff = dt.date.fromisoformat(json.load(open(os.path.join(MARKET, 'manifest.json')))['cutoff'])
    with tempfile.TemporaryDirectory() as tmp:
        z = np.load(os.path.join(MARKET, 'velez_5m.npz'))
        np.save(os.path.join(tmp, 'btcusdt_5m.npy'), z['btc'])
        np.save(os.path.join(tmp, 'ethusdt_5m.npy'), z['eth'])
        np.save(os.path.join(tmp, 'btcusdt_funding.npy'), z['funding'])
        env = dict(os.environ, VELEZ_PAPER_DATA=tmp)
        for path in sorted(glob.glob(os.path.join(VENDOR, 'realdata', 'candidates', '*.json'))):
            subprocess.run([sys.executable, '-I', os.path.join(VENDOR, 'realdata', 'paper.py'), 'one', path, '--out', out],
                           check=True, env=env, stdout=subprocess.DEVNULL)

    PC = _carry_module()
    rec = json.load(open(os.path.join(MARKET, 'carry_series.json')))['series']

    def fetcher(coin, days):
        s = rec[coin]
        return {'spot': {dt.date.fromisoformat(k): v for k, v in s['spot'].items()},
                'perp': {dt.date.fromisoformat(k): v for k, v in s['perp'].items()},
                'fund': {dt.date.fromisoformat(k): (v[0], v[1]) for k, v in s['fund'].items()}}

    for path in sorted(glob.glob(os.path.join(VENDOR, 'carry', 'candidates', '*.json'))):
        run = PC.replay(json.load(open(path)), today=cutoff + dt.timedelta(days=1), fetcher=fetcher)
        json.dump(run, open(os.path.join(out, 'forward_' + os.path.basename(path)), 'w'))
    return {os.path.basename(p): json.load(open(p)) for p in sorted(glob.glob(os.path.join(out, 'forward_*.json')))}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('record'); r.add_argument('--cutoff', required=True, type=dt.date.fromisoformat)
    sub.add_parser('golden')
    a = ap.parse_args()
    if a.cmd == 'record':
        record(a.cutoff)
    else:
        for name, run in replay_all(GOLDEN).items():
            print(name, run['window']['start'], 'to', run['window']['end'], 'equity', run['equity'][-1][1])


if __name__ == '__main__':
    main()
