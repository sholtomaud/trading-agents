"""Server settings, read from an .ini file with the standard library's configparser."""
from __future__ import annotations

import configparser
import datetime as dt
import os
from dataclasses import dataclass, field

DATA_MODES = ('stub', 'store')
MARKETS = ('archive', 'fixtures')
FEEDS = ('binance', 'fake', 'none')

SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(SERVER_DIR)

DEFAULTS = {
    'server': {'host': '127.0.0.1', 'port': '8000', 'static_dir': '', 'heartbeat_seconds': '15'},
    'data': {'dir': '../var', 'runs_dir': '../fixtures/golden', 'mode': 'stub', 'market': 'archive',
             'refresh_seconds': '3600', 'cutoff': ''},
    'feed': {'kind': 'none'},
    'dev': {'market_controls': 'false'},
    'risk': {'max_gross_leverage': '3.0', 'max_trial_drawdown': '0.2', 'max_floor_drawdown': '0.1'},
}


@dataclass(frozen=True)
class Settings:
    host: str = '127.0.0.1'
    port: int = 8000
    static_dir: str | None = None
    heartbeat_seconds: float = 15.0
    data_dir: str = os.path.join(REPO_ROOT, 'var')
    runs_dir: str = os.path.join(REPO_ROOT, 'fixtures', 'golden')
    feed: str = 'none'
    data_mode: str = 'stub'
    market: str = 'archive'
    refresh_seconds: float = 3600.0
    market_cutoff: dt.date | None = None  # fixtures market only: pretend the archive ends here
    dev_market: bool = False              # fixtures market only: POST /api/dev/market moves the cutoff
    max_gross_leverage: float = 3.0       # [risk]: advisory limits for the floor risk manager
    max_trial_drawdown: float = 0.2
    max_floor_drawdown: float = 0.1
    extra: dict = field(default_factory=dict)


def load(path: str | None = None) -> Settings:
    """Read settings from `path` (or $TRADING_AGENTS_CONFIG, or server/config.ini if present).

    Relative paths in the file are resolved against the file's directory; with no file,
    against server/.
    """
    path = path or os.environ.get('TRADING_AGENTS_CONFIG') or os.path.join(SERVER_DIR, 'config.ini')
    cp = configparser.ConfigParser()
    cp.read_dict(DEFAULTS)
    base = SERVER_DIR
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            cp.read_file(f)
        base = os.path.dirname(os.path.abspath(path))

    def resolve(p: str) -> str:
        return p if os.path.isabs(p) else os.path.normpath(os.path.join(base, p))

    static = cp.get('server', 'static_dir').strip()
    mode = cp.get('data', 'mode').strip().lower()
    market = cp.get('data', 'market').strip().lower()
    if mode not in DATA_MODES:
        raise ValueError(f'[data] mode = {mode!r}: expected one of {", ".join(DATA_MODES)}')
    if market not in MARKETS:
        raise ValueError(f'[data] market = {market!r}: expected one of {", ".join(MARKETS)}')
    feed = cp.get('feed', 'kind').strip().lower()
    if feed not in FEEDS:
        raise ValueError(f'[feed] kind = {feed!r}: expected one of {", ".join(FEEDS)}')
    cutoff = cp.get('data', 'cutoff').strip()
    dev_market = cp.getboolean('dev', 'market_controls')
    if (cutoff or dev_market) and market != 'fixtures':
        raise ValueError('[data] cutoff and [dev] market_controls need [data] market = fixtures')
    lev = cp.getfloat('risk', 'max_gross_leverage')
    trial_dd = cp.getfloat('risk', 'max_trial_drawdown')
    floor_dd = cp.getfloat('risk', 'max_floor_drawdown')
    if not lev > 0:
        raise ValueError(f'[risk] max_gross_leverage = {lev}: expected more than 0')
    for name, v in (('max_trial_drawdown', trial_dd), ('max_floor_drawdown', floor_dd)):
        if not 0 < v < 1:
            raise ValueError(f'[risk] {name} = {v}: expected a fraction between 0 and 1')
    extra = {s: dict(cp.items(s)) for s in cp.sections() if s not in DEFAULTS}
    return Settings(
        host=cp.get('server', 'host'),
        port=cp.getint('server', 'port'),
        static_dir=resolve(static) if static else None,
        heartbeat_seconds=cp.getfloat('server', 'heartbeat_seconds'),
        data_dir=resolve(cp.get('data', 'dir')),
        runs_dir=resolve(cp.get('data', 'runs_dir')),
        feed=feed,
        data_mode=mode,
        market=market,
        refresh_seconds=cp.getfloat('data', 'refresh_seconds'),
        market_cutoff=dt.date.fromisoformat(cutoff) if cutoff else None,
        dev_market=dev_market,
        max_gross_leverage=lev,
        max_trial_drawdown=trial_dd,
        max_floor_drawdown=floor_dd,
        extra=extra,
    )
