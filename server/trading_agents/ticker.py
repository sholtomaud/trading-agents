"""The header ticker (GET /api/ticker): the latest price of each symbol on it. Display only.

Prices come from two places: the `price` messages the feed publishes (a Hub listener, for the
trials' symbols) and the feed's own `update` calls (Binance's 24-hour mini ticker, or the fake
feed's recorded closes), which also give the price 24 hours before. A symbol with no price yet is
listed with nulls: nothing is made up.
"""
from __future__ import annotations

import datetime as dt
import threading
from typing import Any, Callable, Iterable

from .models import PriceData


def _feed_symbol(symbol: str) -> str:
    return symbol if symbol.endswith('USDT') else f'{symbol}USDT'


def trial_symbols(source: Any) -> list[str]:
    """The price-feed symbols the trials trade, in order of first use: BTCUSDT for the directional
    engines, each coin's USDT pair for carry."""
    out: list[str] = []
    for c in source.candidates():
        extra = c.model_extra or {}
        syms = [_feed_symbol(x) for x in extra.get('coins') or ['BTC']] if c.engine == 'carry' else ['BTCUSDT']
        for s in syms:
            if s not in out:
                out.append(s)
    return sorted(out)


class Ticker:
    def __init__(self, symbols: Iterable[str]):
        self.symbols: list[str] = []
        for s in symbols:
            if s not in self.symbols:
                self.symbols.append(s)
        self._items: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        # Called with (symbol, price) for every price, also for symbols the header does not show.
        self.listeners: list[Callable[[str, float], None]] = []

    def update(self, symbol: str, price: float, open_24h: float | None, t: dt.datetime | None) -> None:
        for listen in self.listeners:
            listen(symbol, float(price))
        if symbol not in self.symbols:
            return
        with self._lock:
            item = self._items.setdefault(symbol, {'open_24h': None})
            item['price'], item['t'] = float(price), t
            if open_24h is not None:
                item['open_24h'] = float(open_24h)

    def on_publish(self, type_: str, data: Any) -> None:
        """Hub listener: the feed's `price` messages."""
        if type_ == 'price' and isinstance(data, PriceData):
            self.update(data.symbol, data.close, None, data.t)

    def snapshot(self, feed: str) -> dict[str, Any]:
        with self._lock:
            items = [dict(symbol=s, price=self._items.get(s, {}).get('price'),
                          open_24h=self._items.get(s, {}).get('open_24h'), t=self._items.get(s, {}).get('t'))
                     for s in self.symbols]
        return {'feed': feed, 'items': items}
