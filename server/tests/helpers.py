"""Shared test setup: the stub app on the golden fixtures."""
import os

from trading_agents import config
from trading_agents.app import create_app
from trading_agents.source import RunDirSource

ROOT = config.REPO_ROOT
GOLDEN = os.path.join(ROOT, 'fixtures', 'golden')
TRIAL_IDS = ['carry_btc_eth', 'hourly_5x', 'trend_1d']


def stub_app(**settings):
    s = config.Settings(**settings)
    return create_app(s, RunDirSource(s.runs_dir))
