"""CoinGecko's public lists, read without a key: tokenised shares, tokenised funds, the largest coins, categories."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

BASE = 'https://api.coingecko.com/api/v3/'
_MARKETS = 'coins/markets?vs_currency=usd&per_page=250&price_change_percentage=24h,7d,30d,1y'
STOCKS = _MARKETS + '&category=tokenized-stock'
FUNDS = _MARKETS + '&category=tokenized-exchange-traded-funds-etfs'
COINS = _MARKETS
CATEGORIES = 'coins/categories'
MAX_BYTES = 8_000_000


class Refused(Exception):
    """CoinGecko did not answer with data (its rate limit, or no network)."""


def fetch(path: str, timeout: float = 20.0) -> Any:
    req = urllib.request.Request(BASE + path, headers={'Accept': 'application/json', 'User-Agent': 'trading-agents'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(MAX_BYTES))
    except (OSError, ValueError) as e:      # HTTPError and URLError are OSErrors
        raise Refused(f'{type(e).__name__}: {e}') from None
