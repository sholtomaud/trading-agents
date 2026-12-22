"""Replay one carry candidate on recorded daily series; run as a script by engines.py.

    python -I carry_replay.py <vendor carry dir> <candidate.json> <carry_series.json> <today> <out.json>

The series file has the form of fixtures/market/carry_series.json ({"series": {coin: ...}}). Writes
the velez-run/v1 document as paper_carry's own `run` command does (json.dump, default separators),
or nothing when the trial has no complete day yet. Standalone, so it imports nothing from the package.
"""
import datetime as dt
import json
import sys


def main(carry_dir, cand_path, series_path, today, out):
    sys.path.insert(0, carry_dir)
    import paper_carry as PC

    with open(series_path, encoding='utf-8') as f:
        rec = json.load(f)['series']

    def fetcher(coin, _days):
        s = rec[coin]
        return {'spot': {dt.date.fromisoformat(k): v for k, v in s['spot'].items()},
                'perp': {dt.date.fromisoformat(k): v for k, v in s['perp'].items()},
                'fund': {dt.date.fromisoformat(k): (v[0], v[1]) for k, v in s['fund'].items()}}

    with open(cand_path, encoding='utf-8') as f:
        cand = json.load(f)
    run = PC.replay(cand, today=dt.date.fromisoformat(today), fetcher=fetcher)
    if len(run['equity']) < 2:
        return
    with open(out, 'w') as f:
        json.dump(run, f)


if __name__ == '__main__':
    main(*sys.argv[1:])
