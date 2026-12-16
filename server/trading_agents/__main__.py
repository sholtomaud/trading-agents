"""Run the server: python -m trading_agents [--config path/to/config.ini]."""
from __future__ import annotations

import argparse

import uvicorn

from . import config
from .app import create_app
from .source import RunDirSource


def build(settings: config.Settings):
    return create_app(settings, RunDirSource(settings.runs_dir))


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
