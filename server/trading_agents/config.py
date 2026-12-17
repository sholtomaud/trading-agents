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
             'refresh_seconds': '3600', 'cutoff': '', 'universe_size': '50', 'cache_max_gb': '20'},
    'feed': {'kind': 'none'},
    'dev': {'market_controls': 'false'},
    'risk': {'max_gross_leverage': '3.0', 'max_trial_drawdown': '0.2', 'max_floor_drawdown': '0.1'},
    'compute': {'enabled': 'false', 'max_workers': '0', 'min_cpu_headroom': '0.25', 'min_mem_headroom': '0.2',
                'quiet_hours': '', 'quiet_max_workers': '0', 'pause_on_battery': 'true', 'max_attempts': '3',
                'db': ''},
}


@dataclass(frozen=True)
class ComputeSettings:
    """[compute]: the lab's adaptive job pool (server/trading_agents/lab/jobs.py)."""
    enabled: bool = False
    max_workers: int = 0                  # 0: CPUs (cgroup quota if lower) minus one
    min_cpu_headroom: float = 0.25        # add workers only while this share of CPU stays free
    min_mem_headroom: float = 0.2         # ... and this share of memory
    quiet_hours: tuple[dt.time, dt.time] | None = None  # local time; may wrap past midnight
    quiet_max_workers: int = 0
    pause_on_battery: bool = True
    max_attempts: int = 3                 # a job whose worker dies is retried until this many attempts
    db: str = ''                          # empty: <data dir>/lab.sqlite3


def parse_quiet_hours(text: str) -> tuple[dt.time, dt.time] | None:
    """'' -> None; 'HH:MM-HH:MM' -> (start, end)."""
    text = text.strip()
    if not text:
        return None
    try:
        a, b = text.split('-')
        start, end = (dt.time.fromisoformat(x.strip()) for x in (a, b))
        if len(a.strip()) != 5 or len(b.strip()) != 5:
            raise ValueError
    except ValueError:
        raise ValueError(f'[compute] quiet_hours = {text!r}: expected HH:MM-HH:MM, or empty') from None
    return start, end


def _compute(cp: configparser.ConfigParser, resolve) -> ComputeSettings:
    sec = 'compute'
    c = ComputeSettings(
        enabled=cp.getboolean(sec, 'enabled'),
        max_workers=cp.getint(sec, 'max_workers'),
        min_cpu_headroom=cp.getfloat(sec, 'min_cpu_headroom'),
        min_mem_headroom=cp.getfloat(sec, 'min_mem_headroom'),
        quiet_hours=parse_quiet_hours(cp.get(sec, 'quiet_hours')),
        quiet_max_workers=cp.getint(sec, 'quiet_max_workers'),
        pause_on_battery=cp.getboolean(sec, 'pause_on_battery'),
        max_attempts=cp.getint(sec, 'max_attempts'),
        db=resolve(cp.get(sec, 'db').strip()) if cp.get(sec, 'db').strip() else '',
    )
    for name in ('min_cpu_headroom', 'min_mem_headroom'):
        v = getattr(c, name)
        if not 0 <= v < 1:
            raise ValueError(f'[compute] {name} = {v}: expected a fraction from 0 up to 1')
    for name in ('max_workers', 'quiet_max_workers'):
        if getattr(c, name) < 0:
            raise ValueError(f'[compute] {name} = {getattr(c, name)}: expected 0 or more')
    if c.max_attempts < 1:
        raise ValueError(f'[compute] max_attempts = {c.max_attempts}: expected 1 or more')
    return c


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
    compute: ComputeSettings = field(default_factory=ComputeSettings)
    universe_size: int = 50               # [data]: symbols in the lab's default universe
    cache_max_gb: float = 20.0            # [data]: disk cap of the lab's market cache
    extra: dict = field(default_factory=dict)

    @property
    def lab_db(self) -> str:
        """The lab's SQLite file: [compute] db, or <data dir>/lab.sqlite3."""
        return self.compute.db or os.path.join(self.data_dir, 'lab.sqlite3')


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
    universe_size = cp.getint('data', 'universe_size')
    cache_max_gb = cp.getfloat('data', 'cache_max_gb')
    if universe_size < 1:
        raise ValueError(f'[data] universe_size = {universe_size}: expected 1 or more')
    if not cache_max_gb > 0:
        raise ValueError(f'[data] cache_max_gb = {cache_max_gb}: expected more than 0')
    compute = _compute(cp, resolve)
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
        compute=compute,
        universe_size=universe_size,
        cache_max_gb=cache_max_gb,
        extra=extra,
    )
