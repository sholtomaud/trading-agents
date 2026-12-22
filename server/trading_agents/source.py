"""Where the server's trials come from.

`TrialSource` is the interface the API and the stream read. `RunDirSource` is the work
package 1 stub: it serves the velez-run/v1 documents in a directory (fixtures/golden by
default) as they are. The SQLite store (work package 2) implements the same interface.
"""
from __future__ import annotations

import datetime as dt
import json
import os
from typing import Any, Protocol

from . import trials as T
from .models import Candidate, Event, Trade, Trial


class TrialSource(Protocol):
    def trial_ids(self) -> list[str]: ...
    def trial(self, tid: str) -> Trial | None: ...
    def run_bytes(self, tid: str) -> bytes | None: ...
    def trades(self, tid: str) -> list[Trade]: ...
    def events(self) -> list[Event]: ...
    def candidates(self) -> list[Candidate]: ...
    def data_as_of(self) -> dt.date | None: ...


class RunDirSource:
    """Read-only: candidates from vendor/, run documents from `runs_dir/forward_<id>.json`."""

    def __init__(self, runs_dir: str, candidate_globs: tuple[str, ...] = T.CANDIDATE_GLOBS):
        self.runs_dir = runs_dir
        self._cands = T.load_candidates(candidate_globs)
        self._events: list[Event] | None = None

    def _path(self, tid: str) -> str:
        return os.path.join(self.runs_dir, f'forward_{tid}.json')

    def _run(self, tid: str) -> dict[str, Any] | None:
        raw = self.run_bytes(tid)
        return json.loads(raw) if raw is not None else None

    def trial_ids(self) -> list[str]:
        return list(self._cands)

    def run_bytes(self, tid: str) -> bytes | None:
        if tid not in self._cands or not os.path.exists(self._path(tid)):
            return None
        with open(self._path(tid), 'rb') as f:
            return f.read()

    def trial(self, tid: str) -> Trial | None:
        if tid not in self._cands:
            return None
        return T.build_trial(tid, self._cands[tid], self._run(tid), data_as_of=self.data_as_of())

    def trades(self, tid: str) -> list[Trade]:
        return T.trades(tid, self._cands[tid], self._run(tid)) if tid in self._cands else []

    def events(self) -> list[Event]:
        if self._events is None:
            self._events = T.derived_events([(self.trial(t), self.trades(t)) for t in self.trial_ids()])
        return self._events

    def candidates(self) -> list[Candidate]:
        return [T.candidate_model(tid, c) for tid, c in self._cands.items()]

    def add_event(self, e: Event) -> None:
        """Keep an event raised by the server (the floor risk manager) for as long as it runs."""
        self.events().append(e)

    def data_as_of(self) -> dt.date | None:
        ends = []
        for tid in self._cands:
            run = self._run(tid)
            if run:
                ends.append(dt.date.fromisoformat(run['window']['end']))
        return max(ends) if ends else None
