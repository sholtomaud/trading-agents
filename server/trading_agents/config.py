"""Server settings, read from an .ini file with the standard library's configparser."""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field

DATA_MODES = ('stub', 'store')
MARKETS = ('archive', 'fixtures')

SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(SERVER_DIR)

DEFAULTS = {
    'server': {'host': '127.0.0.1', 'port': '8000', 'static_dir': '', 'heartbeat_seconds': '15'},
    'data': {'dir': '../var', 'runs_dir': '../fixtures/golden', 'mode': 'stub', 'market': 'archive'},
    'feed': {'kind': 'none'},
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
    extra = {s: dict(cp.items(s)) for s in cp.sections() if s not in DEFAULTS}
    return Settings(
        host=cp.get('server', 'host'),
        port=cp.getint('server', 'port'),
        static_dir=resolve(static) if static else None,
        heartbeat_seconds=cp.getfloat('server', 'heartbeat_seconds'),
        data_dir=resolve(cp.get('data', 'dir')),
        runs_dir=resolve(cp.get('data', 'runs_dir')),
        feed=cp.get('feed', 'kind').strip().lower(),
        data_mode=mode,
        market=market,
        extra=extra,
    )
