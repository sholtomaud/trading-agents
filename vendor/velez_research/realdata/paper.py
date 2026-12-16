#!/usr/bin/env python3
"""Forward paper trial for frozen candidates.

Each file in candidates/ holds a frozen genome and the date its trial starts. Every run
downloads the latest public Binance data, replays each candidate from its trial start to
the newest complete day, and writes a velez-run/v1 file (window kind "forward") that
research/report/velez_report.py turns into the investor report.

Nothing is stateful: each run recomputes the whole trial from the frozen genome, so the
result is reproducible and can't drift. Only days after the freeze date are used.

    python paper.py fetch                 # recent data into $VELEZ_PAPER_DATA (default data_paper/)
    python paper.py run --out runs/       # one run file per candidate

Data lag: the public archive publishes a day's 5m candles the next day, and BTC funding
rates only monthly. Until a month's funding file appears, the last known rate is carried
forward; the numbers firm up when it lands.
"""
import argparse, datetime as dt, glob, json, os, subprocess, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PAPER_DATA = os.environ.get('VELEZ_PAPER_DATA', os.path.join(HERE, 'data_paper'))
CANDIDATES = os.environ.get('VELEZ_CANDIDATES', os.path.join(HERE, 'candidates'))
WARMUP_DAYS = 260   # longest lookback: trend 200 days + volatility window, with margin

def _month_iter(start, end):
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        yield y, m
        m += 1
        if m > 12: y, m = y + 1, 1

def fetch(earliest_start=None):
    os.environ.setdefault('VELEZ_RESEARCH_DATA', PAPER_DATA)
    sys.path.insert(0, HERE)
    from velez_gate import BASE_URL, _get, _zip_csv
    os.makedirs(PAPER_DATA, exist_ok=True)
    starts = [dt.date.fromisoformat(json.load(open(p))['trial_start']) for p in glob.glob(os.path.join(CANDIDATES, '*.json'))]
    first = (earliest_start or min(starts)) - dt.timedelta(days=WARMUP_DAYS)
    today = dt.datetime.now(dt.timezone.utc).date()

    def klines(sym):
        rows = []
        for y, m in _month_iter(first, today):
            blob = _get(f'{BASE_URL}/spot/monthly/klines/{sym}/5m/{sym}-5m-{y}-{m:02d}.zip')
            texts = [_zip_csv(blob)] if blob else []
            if not blob:   # month not published yet: use daily files
                d = dt.date(y, m, 1)
                while d.month == m and d < today:
                    b = _get(f'{BASE_URL}/spot/daily/klines/{sym}/5m/{sym}-5m-{d.isoformat()}.zip')
                    if b: texts.append(_zip_csv(b))
                    d += dt.timedelta(days=1)
            for text in texts:
                for line in text.splitlines():
                    f = line.split(',')
                    if not f[0].isdigit():
                        continue
                    t = int(f[0]); t = t // 1000 if t > 10**14 else t
                    rows.append((t, float(f[1]), float(f[2]), float(f[3]), float(f[4]), float(f[5]), float(f[9])))
        a = np.array(sorted(set(rows)))
        np.save(os.path.join(PAPER_DATA, f'{sym.lower()}_5m.npy'), a)
        print(sym, len(a), 'bars, last', str(np.datetime64(int(a[-1, 0]), 'ms')))

    klines('BTCUSDT'); klines('ETHUSDT')
    rows = []
    for y, m in _month_iter(first - dt.timedelta(days=40), today):
        blob = _get(f'{BASE_URL}/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-{y}-{m:02d}.zip')
        if blob:
            for line in _zip_csv(blob).splitlines():
                f = line.split(',')
                if f[0].isdigit():
                    rows.append((int(f[0]), float(f[-1])))
    a = np.array(sorted(set(rows)))
    np.save(os.path.join(PAPER_DATA, 'btcusdt_funding.npy'), a)
    print('funding', len(a), 'prints, last', str(np.datetime64(int(a[-1, 0]), 'ms')))

def run_one(path, out):
    """Replay one candidate; runs in its own process because the bar size is fixed at import."""
    c = json.load(open(path))
    os.environ['VELEZ_RESEARCH_DATA'] = PAPER_DATA
    os.environ['VELEZ_BAR'] = c['bar'] if c['engine'] == 'velez_gate' else '5m'
    sys.path.insert(0, HERE)
    start_ms = int(dt.datetime.fromisoformat(c['trial_start']).replace(tzinfo=dt.timezone.utc).timestamp() * 1000)
    desc = (f"Frozen on {c['frozen_on']}; every day shown came after that. {c['why']}")
    if c['engine'] == 'velez_gate':
        import velez_gate as v
        T, C, REG, X, _, _ = v.prepare(c['features'])
        a = int(np.searchsorted(T, start_ms))
        days = (len(C) - a) // v.DAY
        if days < 2:
            print(f"{c['name']}: trial starts {c['trial_start']}, {days} complete day(s) so far; no report yet")
            return None
        # only whole days, so the last point is a completed close
        b = a + days * v.DAY
        run = v.to_run(c['genome'], T, C, REG, X, a, b, c['fee'], c['slip'], c['lev'], c['name'], desc, 'forward',
                       dict(features=c['features'], frozen_on=c['frozen_on']), None)
    else:
        import trend_gate as tg
        tg.DATA = PAPER_DATA
        T, C = tg.daily()
        if T[-1] % 86_400_000 < 86_100_000:   # last day incomplete (its final 5m bar is not 23:55)
            T, C = T[:-1], C[:-1]
        a = int(np.searchsorted(T, start_ms))
        if len(C) - a < 3:
            print(f"{c['name']}: trial starts {c['trial_start']}, {max(len(C) - a - 1, 0)} complete day(s) so far; no report yet")
            return None
        run = tg.to_run(c['genome'], T, C, a, len(C) - 1, c['name'], desc, 'forward', None, fee=c['fee'])
    run['trial'] = dict(start=c['trial_start'], planned_days=c['trial_days'], frozen_on=c['frozen_on'])
    os.makedirs(out, exist_ok=True)
    dest = os.path.join(out, f"forward_{os.path.splitext(os.path.basename(path))[0]}.json")
    json.dump(run, open(dest, 'w'))
    print(f"{c['name']}: {run['window']['start']} to {run['window']['end']}, equity {run['equity'][-1][1]:,.0f} -> {dest}")
    return dest

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('fetch')
    r = sub.add_parser('run'); r.add_argument('--out', default=os.path.join(HERE, 'runs'))
    one = sub.add_parser('one'); one.add_argument('candidate'); one.add_argument('--out', required=True)
    a = ap.parse_args()
    if a.cmd == 'fetch':
        fetch()
    elif a.cmd == 'one':
        run_one(a.candidate, a.out)
    else:
        for p in sorted(glob.glob(os.path.join(CANDIDATES, '*.json'))):
            subprocess.run([sys.executable, '-I', os.path.abspath(__file__), 'one', p, '--out', a.out], check=True,
                           env=dict(os.environ, VELEZ_PAPER_DATA=PAPER_DATA))

if __name__ == '__main__':
    main()
