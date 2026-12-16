"""Run the server: python -m trading_agents [--config path/to/config.ini]."""
from __future__ import annotations

import argparse
import os

import uvicorn

from . import config
from .app import create_app
from .source import RunDirSource

STORE_FILE = 'trading_agents.sqlite3'


def build(settings: config.Settings):
    if settings.data_mode != 'store':
        return create_app(settings, RunDirSource(settings.runs_dir))
    from .market import ArchiveMarket, FixtureMarket
    from .refresh import Refresher
    from .store import Store

    store = Store(os.path.join(settings.data_dir, STORE_FILE))
    market = (FixtureMarket() if settings.market == 'fixtures'
              else ArchiveMarket(os.path.join(settings.data_dir, 'downloads')))
    refresher = Refresher(store, market)  # takes the Hub's next_seq when its loop starts
    app = create_app(settings, store, background=(refresher.run_forever,))
    app.state.refresher = refresher
    return app


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--config', help='.ini file (default: $TRADING_AGENTS_CONFIG or server/config.ini)')
    ap.add_argument('--host')
    ap.add_argument('--port', type=int)
    a = ap.parse_args()
    s = config.load(a.config)
    uvicorn.run(build(s), host=a.host or s.host, port=a.port or s.port, log_level='info')


if __name__ == '__main__':
    main()
