"""Shared test setup: the stub app on the golden fixtures, and a store refreshed from them."""
import atexit
import datetime as dt
import functools
import os
import shutil
import sqlite3
import tempfile

from trading_agents import config
from trading_agents.app import create_app
from trading_agents.source import RunDirSource

ROOT = config.REPO_ROOT
GOLDEN = os.path.join(ROOT, 'fixtures', 'golden')
TRIAL_IDS = ['carry_btc_eth', 'hourly_5x', 'trend_1d']


def stub_app(**settings):
    s = config.Settings(**settings)
    return create_app(s, RunDirSource(s.runs_dir))


D14 = dt.date(2026, 12, 14)
D15 = dt.date(2026, 12, 15)
NOW = dt.datetime(2026, 12, 16, 3, 0, tzinfo=dt.timezone.utc)


class Counter:
    """Stands in for Hub.next_seq."""

    def __init__(self, start=0):
        self.seq = start

    def __call__(self):
        self.seq += 1
        return self.seq


@functools.cache
def refreshed_store():
    """A store filled from the fixtures in two refreshes: archive ending 2026-12-14, then 2026-12-15.

    Built once per test run (each replay takes a few seconds) and shared read-only. Returns the
    database path and the two RefreshResults. Tests that write must copy the file first.
    """
    from trading_agents.market import FixtureMarket
    from trading_agents.refresh import Refresher
    from trading_agents.store import Store

    tmp = tempfile.mkdtemp(prefix='ta-store-')
    atexit.register(shutil.rmtree, tmp, True)
    path = os.path.join(tmp, 'store.sqlite3')
    store = Store(path)
    market = FixtureMarket(cutoff=D14)
    r = Refresher(store, market, next_seq=Counter(), clock=lambda: NOW)
    first = r.refresh()
    market.cutoff = D15
    second = r.refresh()
    store.close()
    return path, first, second


def copy_store(dest_dir):
    """A private, writable copy of refreshed_store()'s database."""
    path = os.path.join(dest_dir, 'store.sqlite3')
    shutil.copyfile(refreshed_store()[0], path)
    return path


def dump(path):
    """Every row of every table, for "nothing changed" checks."""
    con = sqlite3.connect(path)
    try:
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        return {n: con.execute(f'SELECT * FROM {n} ORDER BY 1, 2').fetchall() for n in names}
    finally:
        con.close()
