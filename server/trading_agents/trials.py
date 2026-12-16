"""Turn frozen candidate files and velez-run/v1 documents into the schema-v0 objects.

Shared by every trial source (the stub's run files, the SQLite store), so a Trial means the
same thing whichever one produced it.
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
from typing import Any

from .config import REPO_ROOT
from .models import Candidate, Event, Trade, Trial, TrialSummary

VENDOR = os.path.join(REPO_ROOT, 'vendor', 'velez_research')
CANDIDATE_GLOBS = (os.path.join(VENDOR, 'realdata', 'candidates', '*.json'),
                   os.path.join(VENDOR, 'carry', 'candidates', '*.json'))
DEFAULT_PLANNED_DAYS = 90
DIRECTIONAL_SYMBOL = 'BTCUSDT'


def candidate_files(globs: tuple[str, ...] = CANDIDATE_GLOBS) -> dict[str, str]:
    """{trial id: path}, the id being the candidate file name without .json."""
    out = {}
    for pattern in globs:
        for path in sorted(glob.glob(pattern)):
            out[os.path.splitext(os.path.basename(path))[0]] = path
    return dict(sorted(out.items()))


def load_candidates(globs: tuple[str, ...] = CANDIDATE_GLOBS) -> dict[str, dict[str, Any]]:
    out = {}
    for tid, path in candidate_files(globs).items():
        with open(path, encoding='utf-8') as f:
            out[tid] = json.load(f)
    return out


def candidate_model(tid: str, cand: dict[str, Any]) -> Candidate:
    public = {k: v for k, v in cand.items() if k != 'genome'}
    return Candidate(id=tid, **public)


def trade_symbol(cand: dict[str, Any], index: int) -> str:
    if cand['engine'] == 'carry':
        coins = cand.get('coins') or ['BTC']
        return coins[index % len(coins)]
    return DIRECTIONAL_SYMBOL


def trades(tid: str, cand: dict[str, Any], run: dict[str, Any] | None) -> list[Trade]:
    if not run:
        return []
    return [Trade(trial_id=tid, index=i, symbol=trade_symbol(cand, i), **t) for i, t in enumerate(run.get('trades') or [])]


def is_estimated(cand: dict[str, Any], run: dict[str, Any] | None) -> bool:
    if not run or cand['engine'] != 'carry':
        return False
    return int((run.get('config') or {}).get('estimated_funding_prints') or 0) > 0


def status_of(cand: dict[str, Any], run: dict[str, Any] | None) -> str:
    if not run or len(run.get('equity') or []) < 2:
        return 'waiting'
    start = dt.date.fromisoformat(cand['trial_start'])
    end = dt.date.fromisoformat(run['window']['end'])
    if (end - start).days + 1 >= int(cand.get('trial_days', DEFAULT_PLANNED_DAYS)):
        return 'finished'
    return 'running'


def build_trial(tid: str, cand: dict[str, Any], run: dict[str, Any] | None, data_as_of: dt.date | None = None,
                status: str | None = None) -> Trial:
    """The schema-v0 Trial for one candidate and its latest run document (None before the first day)."""
    ts = trades(tid, cand, run)
    bench = (run or {}).get('benchmark')
    end = dt.date.fromisoformat(run['window']['end']) if run else data_as_of
    return Trial(
        id=tid,
        name=(run or {}).get('strategy') or cand['name'],
        engine=cand['engine'],
        bar=cand.get('bar') if cand['engine'] != 'carry' else None,
        frozen_on=cand.get('frozen_on') or cand['trial_start'],
        trial_start=cand['trial_start'],
        planned_days=int(cand.get('trial_days', DEFAULT_PLANNED_DAYS)),
        why=cand['why'],
        caveat=(run or {}).get('caveat') or cand.get('caveat'),
        status=status or status_of(cand, run),
        start_capital=float((run or {}).get('start_capital', 10000.0)),
        open_positions=[t for t in ts if t.exit_time is None],
        trade_count=len(ts),
        fees_paid=round(sum(t.fee for t in ts), 2),
        data_as_of=end,
        estimated=is_estimated(cand, run),
        equity=(run or {}).get('equity') or [],
        benchmark=bench,
    )


def summary(trial: Trial) -> TrialSummary:
    return TrialSummary(**trial.model_dump(exclude={'equity', 'benchmark'}))


def _ts(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text.replace('Z', '+00:00'))


def _money(x: float) -> str:
    """`$9,975.23`, `−$344.58`: the client's money format (a real minus sign before the dollar)."""
    text = f'{abs(x):,.2f}'
    return ('−$' if x < 0 and text != '0.00' else '$') + text


def derived_events(trials: list[tuple[Trial, list[Trade]]]) -> list[Event]:
    """The activity a run document implies, oldest first, numbered from 1.

    Used by the stub server, which has no event history of its own.
    """
    raw: list[tuple[dt.datetime, str, str, str]] = []
    for t, all_trades in trials:
        start = dt.datetime.combine(t.trial_start, dt.time(), dt.timezone.utc)
        raw.append((start, 'trial_started', t.id, f'{t.name} started its {t.planned_days}-day paper trial.'))
        if t.status == 'waiting':
            continue
        for tr in all_trades:
            raw.append((_ts(tr.entry_time), 'position_opened', t.id,
                        f'{t.name} opened {tr.side} {tr.symbol}, {_money(tr.notional)} at {tr.entry_price:,.2f}.'))
            if tr.exit_time:
                raw.append((_ts(tr.exit_time), 'position_closed', t.id,
                            f'{t.name} closed {tr.side} {tr.symbol} at {tr.exit_price:,.2f}, '
                            f'P&L {_money(tr.pnl) if tr.pnl is not None else "n/a"} after fees.'))
        if t.equity:
            day, value = t.equity[-1]
            close = dt.datetime.combine(day, dt.time(), dt.timezone.utc) + dt.timedelta(days=1)
            raw.append((close, 'day_closed', t.id, f'{t.name} marked {day.isoformat()} at {_money(value)}.'))
    raw.sort(key=lambda r: (r[0], r[2], r[1]))
    return [Event(seq=i + 1, ts=ts, kind=kind, trial_id=tid, message=msg) for i, (ts, kind, tid, msg) in enumerate(raw)]

