"""Run the lab's rooms for a few generations in this process, without the server:

    python -m trading_agents.lab --config server/config.ini --generations 5 [--reset] [--now 2026-12-16T09:00:00Z]

Jobs run one after another here (no worker pool), on the same windows, data and costs as in the
server. With --now the clock starts there and moves on one generation per round, so a run from
fixtures is reproducible (the e2e tests snapshot such a lab). --reset deletes the lab database first;
--queue-next leaves every agent's next generation queued, as a lab in the middle of a run would be.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys

from .. import config
from .rooms import Lab


class SteppedClock:
    def __init__(self, t: dt.datetime):
        self.t = t

    def __call__(self) -> dt.datetime:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += dt.timedelta(seconds=seconds)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog='python -m trading_agents.lab', description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--config', help='.ini file (default: $TRADING_AGENTS_CONFIG or server/config.ini)')
    ap.add_argument('--generations', type=int, required=True)
    ap.add_argument('--reset', action='store_true', help='delete the lab database first')
    ap.add_argument('--queue-next', action='store_true',
                    help="then queue every agent's next generation without running it, as a running lab would be")
    ap.add_argument('--now', help='start the clock here (ISO time) instead of the wall clock')
    a = ap.parse_args(argv)
    s = config.load(a.config)
    if not s.lab.enabled:
        sys.exit('[lab] enabled is false in the config')
    if a.reset:
        for suffix in ('', '-wal', '-shm'):
            if os.path.exists(s.lab_db + suffix):
                os.remove(s.lab_db + suffix)
    start = dt.datetime.fromisoformat(a.now.replace('Z', '+00:00')) if a.now else dt.datetime.now(dt.timezone.utc)
    lab = Lab(s, clock=SteppedClock(start))
    try:
        lab.setup()
        lab.run_inline(a.generations)
        if a.queue_next:
            lab.clock.advance(s.lab.generation_seconds)
            lab.tick()
        ov = lab.overview()
        for r in ov['rooms']:
            print(f"{r['name']}: {r['agents']} agents, {r['trials']} trials, {r['tests']} tested, "
                  f"{r['graduations']} graduated, archive {r['archive']['filled']}/{r['archive']['cells']}")
    finally:
        lab.close()


if __name__ == '__main__':
    main()
