"""Run the server: python -m trading_agents [--config path/to/config.ini]."""
from __future__ import annotations

import argparse
import os

import uvicorn

from . import config
from .app import create_app
from .feed import make_feed
from .floor import run_floor
from .live.desk import make_desk, run_desk
from .livefeed import run_live
from .markets.service import run_markets
from .ceo.service import run_ceo
from .pool import run_fund
from .settings_form import overlay
from .source import RunDirSource

STORE_FILE = 'trading_agents.sqlite3'


def make_pool(settings: config.Settings):
    """The lab's adaptive job pool, or None when [compute] is off."""
    if not settings.compute.enabled:
        return None
    from .lab.jobs import AdaptivePool, JobQueue
    queue = JobQueue(settings.lab_db, max_attempts=settings.compute.max_attempts)
    return AdaptivePool(queue, settings.compute)


def make_lab(settings: config.Settings, pool):
    """The lab's rooms, or None when [lab] is off. They train only with the pool ([compute] enabled);
    without it the API shows the lab as it was left."""
    if not settings.lab.enabled:
        return None
    from .lab.rooms import Lab
    return Lab(settings, pool=pool)


def _wire_lab(app, lab) -> None:
    """The lab stops spawning and scheduling families a family_ban directive bars (docs/ceo-plan.md)."""
    if lab is not None:
        lab.barred = app.state.ctx.ceo.lab_barred


async def run_sims(ctx) -> None:
    if ctx.sims is not None:
        await ctx.sims.run(ctx)


def _wire_sims(app) -> None:
    """Simulations use the settings in force when a batch starts, so what the owner saves in the app counts."""
    ctx = app.state.ctx
    if ctx.settings.sims.enabled:
        from .sims.service import SimService
        ctx.sims = SimService(lambda: ctx.settings)


def build(settings: config.Settings):
    feed = make_feed(settings)
    saved = overlay(settings)   # the lab is built before the app: read what the settings forms saved
    pool = make_pool(saved)
    lab = make_lab(saved, pool)
    feeds = ((feed.run, run_live) if feed is not None else ()) + (run_floor, run_fund, run_ceo, run_desk, run_markets, run_sims) + ((pool.run,) if pool is not None else ())
    if lab is not None and pool is not None:
        feeds += (lab.run,)
    if settings.data_mode != 'store':
        app = create_app(settings, RunDirSource(settings.runs_dir), background=feeds)
        app.state.feed = feed
        app.state.ctx.pool = pool
        app.state.ctx.lab = lab
        _wire_lab(app, lab)
        app.state.ctx.desk = make_desk(app.state.ctx)
        _wire_sims(app)
        return app
    from .market import ArchiveMarket, FixtureMarket
    from .refresh import Refresher
    from .store import Store

    store = Store(os.path.join(settings.data_dir, STORE_FILE))
    market = (FixtureMarket(cutoff=settings.market_cutoff) if settings.market == 'fixtures'
              else ArchiveMarket(os.path.join(settings.data_dir, 'downloads')))
    # Takes the Hub's next_seq when its loop starts; each result is broadcast on /ws.
    refresher = Refresher(store, market, interval=settings.refresh_seconds)
    app = create_app(settings, store, background=(refresher.run_forever, *feeds))
    app.state.feed = feed
    app.state.ctx.pool = pool
    app.state.ctx.lab = lab
    _wire_lab(app, lab)
    app.state.ctx.desk = make_desk(app.state.ctx)
    _wire_sims(app)
    if app.state.ctx.desk is not None:
        refresher.already_logged = app.state.ctx.desk.announced
    refresher.on_result = app.state.ctx.publish_refresh
    app.state.refresher = refresher
    if settings.dev_market:
        from .dev import add_market_controls
        add_market_controls(app, refresher)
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
