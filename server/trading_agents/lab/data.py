"""The lab's market data: a cache of the Binance public archive for many symbols.

`SymbolCache` keeps `<data dir>/market/`:

    market/manifest.sqlite3                       sha256, size, coverage and last use of every month
    market/<spot|perp>/<interval>/<SYMBOL>/<YYYY-MM>.npy   klines, (n, 7) in types.BAR_COLUMNS order
    market/funding/<SYMBOL>/<YYYY-MM>.npy         funding prints, (n, 2): t_ms, rate
    market/universe-<YYYY-MM>.json                the ranked symbol universe for that month

Months are downloaded as the archive publishes them, the way the vendored `paper.py fetch` does:
the monthly zip once the month is over, daily zips for the current month (and for a month just
over whose monthly zip is not out yet). A month counts as *complete* once its monthly zip has been
read, or once it ended `SETTLE_DAYS` ago with no monthly zip (the symbol did not trade then); a
complete month is never downloaded again while its file matches the manifest's sha256. Every read
checks the hash; a file that does not match is deleted and downloaded again. An incomplete month
asks only for the days after the last one it has, at most once per `REFRESH_SECONDS`.

Funding comes from the monthly fundingRate files only (the archive publishes no daily funding), so
the current month has none until its file appears.

The cache keeps its files under `max_bytes` (`[data] cache_max_gb`) by deleting the least recently
used months, never one that the current request needs. Several processes may share a cache: the
manifest is SQLite and files are replaced atomically; two processes may occasionally download the
same month at once, which wastes a download but stays correct.

`HttpArchive` downloads from data.binance.vision and lists symbols through the archive's S3
bucket listing. `FixtureArchive` serves fixtures/market (BTCUSDT and ETHUSDT 5m spot, coarser
intervals resampled from them, BTCUSDT funding), so tests run offline. Archive contents are
untrusted: symbol names are checked before they become paths.
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import functools
import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Callable, Protocol

import numpy as np

from ..config import REPO_ROOT, Settings
from .types import BAR_COLUMNS, Bars, Funding

BASE_URL = 'https://data.binance.vision/data'
LISTING_URL = 'https://s3-ap-northeast-1.amazonaws.com/data.binance.vision'
FIXTURES = os.path.join(REPO_ROOT, 'fixtures', 'market')

INTERVAL_MS = {'1m': 60_000, '3m': 180_000, '5m': 300_000, '15m': 900_000, '30m': 1_800_000,
               '1h': 3_600_000, '2h': 7_200_000, '4h': 14_400_000, '6h': 21_600_000, '8h': 28_800_000,
               '12h': 43_200_000, '1d': 86_400_000}
MARKETS = {'spot': 'spot', 'perp': 'futures/um'}
SYMBOL = re.compile(r'^[A-Z0-9]{2,30}$')
# Stablecoins and fiat quoted in USDT: a "USDT pair" on them is not a market worth searching.
STABLES = frozenset({'USDC', 'FDUSD', 'TUSD', 'BUSD', 'DAI', 'USDP', 'USDE', 'USD1', 'PYUSD', 'EUR', 'EURI',
                     'AEUR', 'GBP', 'TRY', 'BRL', 'XUSD', 'BFUSD', 'RLUSD', 'USDS'})
SETTLE_DAYS = 7         # a monthly zip appears within days of the month's end
REFRESH_SECONDS = 3600  # an incomplete month asks the archive again at most this often
DAY_MS = 86_400_000


class ArchiveError(Exception):
    """The archive answered with something other than the file or a 404."""


class Archive(Protocol):
    def fetch(self, url: str) -> bytes | None:
        """The zip at `url`, or None if the archive does not have it (404)."""

    def list(self, prefix: str) -> list[str]:
        """Names of the 'directories' under an archive prefix such as data/spot/daily/klines/."""


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _ms(day: dt.date) -> int:
    return int(dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc).timestamp() * 1000)


def _month_start(y: int, m: int) -> dt.date:
    return dt.date(y, m, 1)


def _next_month(day: dt.date) -> dt.date:
    return dt.date(day.year + day.month // 12, day.month % 12 + 1, 1)


def _months(start: dt.date, end: dt.date) -> list[dt.date]:
    """First days of the months that overlap [start, end)."""
    out, m = [], dt.date(start.year, start.month, 1)
    while m < end:
        out.append(m)
        m = _next_month(m)
    return out


def _zip_csv(blob: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return zf.read(zf.namelist()[0]).decode()


def parse_klines(text: str) -> np.ndarray:
    """Archive kline CSV -> (n, 7): open time (ms), open, high, low, close, volume, taker buy volume."""
    rows = []
    for line in text.splitlines():
        f = line.split(',')
        if not f[0].isdigit():
            continue
        t = int(f[0])
        t = t // 1000 if t > 10 ** 14 else t   # 2025+ spot files use microseconds
        rows.append((t, float(f[1]), float(f[2]), float(f[3]), float(f[4]), float(f[5]), float(f[9])))
    return np.array(rows, dtype=float).reshape(-1, len(BAR_COLUMNS))


def parse_funding(text: str) -> np.ndarray:
    rows = [(int(f[0]), float(f[-1])) for f in (line.split(',') for line in text.splitlines()) if f[0].isdigit()]
    return np.array(rows, dtype=float).reshape(-1, 2)


def _quote_volume(text: str) -> float:
    return sum(float(f[7]) for f in (line.split(',') for line in text.splitlines()) if f[0].isdigit())


def _dedup(a: np.ndarray) -> np.ndarray:
    if not len(a):
        return a
    _, idx = np.unique(a[:, 0], return_index=True)
    return a[idx]


# -- archives -------------------------------------------------------------------------------------

class HttpArchive:
    """data.binance.vision over HTTPS. `urlopen` is injectable; only the archive's hosts are fetched."""

    def __init__(self, urlopen: Callable[..., Any] = urllib.request.urlopen, timeout: float = 60.0):
        self.urlopen, self.timeout = urlopen, timeout

    def _get(self, url: str) -> bytes | None:
        try:
            with self.urlopen(urllib.request.Request(url, headers={'User-Agent': 'trading-agents'}),
                              timeout=self.timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise ArchiveError(f'{url}: HTTP {e.code}') from e
        except (urllib.error.URLError, OSError) as e:
            raise ArchiveError(f'{url}: {e}') from e

    def fetch(self, url: str) -> bytes | None:
        if not url.startswith(BASE_URL + '/'):
            raise ValueError(f'not an archive URL: {url}')
        return self._get(url)

    def list(self, prefix: str) -> list[str]:
        names: list[str] = []
        marker = ''
        while True:
            url = f'{LISTING_URL}?delimiter=/&prefix={prefix}' + (f'&marker={urllib.parse.quote(marker)}' if marker else '')
            blob = self._get(url)
            if blob is None:
                raise ArchiveError(f'{url}: not found')
            root = ET.fromstring(blob)
            ns = root.tag[:root.tag.index('}') + 1] if root.tag.startswith('{') else ''
            for p in root.iter(f'{ns}Prefix'):
                text = p.text or ''
                if text != prefix and text.startswith(prefix):
                    names.append(text[len(prefix):].strip('/'))
            truncated = (root.findtext(f'{ns}IsTruncated') or '').lower() == 'true'
            marker = root.findtext(f'{ns}NextMarker') or ''
            if not truncated or not marker:
                return names


def _resample(a: np.ndarray, step_ms: int) -> np.ndarray:
    if step_ms == 300_000 or not len(a):
        return a
    keys = (a[:, 0] // step_ms).astype(np.int64)
    bounds = np.flatnonzero(np.diff(keys)) + 1
    out = []
    for g in np.split(a, bounds):
        out.append((float((g[0, 0] // step_ms) * step_ms), g[0, 1], g[:, 2].max(), g[:, 3].min(), g[-1, 4],
                    g[:, 5].sum(), g[:, 6].sum()))
    return np.array(out, dtype=float).reshape(-1, len(BAR_COLUMNS))


def _zip(name: str, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, text)
    return buf.getvalue()


class FixtureArchive:
    """fixtures/market served as if it were the archive: BTCUSDT and ETHUSDT spot klines (5m as
    recorded; 15m to 1d resampled from them) and BTCUSDT funding, for the months and days the
    fixtures cover completely. Everything else is a 404. Quote volume (column 7, used only to rank
    the universe) is approximated as the sum of volume x close over 5m bars."""

    KLINE = re.compile(r'^/(spot|futures/um)/(monthly|daily)/klines/([A-Z0-9]+)/(\w+)/\3-\4-'
                       r'(\d{4})-(\d{2})(?:-(\d{2}))?\.zip$')
    FUNDING = re.compile(r'^/futures/um/monthly/fundingRate/([A-Z0-9]+)/\1-fundingRate-(\d{4})-(\d{2})\.zip$')

    def __init__(self, directory: str = FIXTURES):
        self.directory = directory

    @functools.cached_property
    def _arrays(self) -> tuple[dict[str, np.ndarray], np.ndarray, dt.date]:
        with np.load(os.path.join(self.directory, 'velez_5m.npz')) as z:
            klines = {'BTCUSDT': z['btc'], 'ETHUSDT': z['eth']}
            funding = z['funding']
        with open(os.path.join(self.directory, 'manifest.json'), encoding='utf-8') as f:
            cutoff = dt.date.fromisoformat(json.load(f)['cutoff'])
        return klines, funding, cutoff

    def list(self, prefix: str) -> list[str]:
        if prefix.rstrip('/') in ('data/spot/daily/klines', 'data/futures/um/daily/klines',
                                  'data/spot/monthly/klines', 'data/futures/um/monthly/klines'):
            return sorted(self._arrays[0])
        return []

    def fetch(self, url: str) -> bytes | None:
        if not url.startswith(BASE_URL + '/'):
            raise ValueError(f'not an archive URL: {url}')
        path = url[len(BASE_URL):]
        klines, funding, cutoff = self._arrays
        m = self.FUNDING.match(path)
        if m:
            sym, y, mo = m.group(1), int(m.group(2)), int(m.group(3))
            start = _month_start(y, mo)
            if sym != 'BTCUSDT' or _next_month(start) > cutoff + dt.timedelta(days=1):
                return None
            rows = funding[(funding[:, 0] >= _ms(start)) & (funding[:, 0] < _ms(_next_month(start)))]
            if not len(rows):
                return None
            text = 'calc_time,funding_interval_hours,last_funding_rate\n' + ''.join(
                f'{int(t)},8,{float(r)!r}\n' for t, r in rows)
            return _zip(path.rsplit('/', 1)[1].replace('.zip', '.csv'), text)
        m = self.KLINE.match(path)
        if not m or m.group(1) != 'spot' or m.group(3) not in klines or m.group(4) not in INTERVAL_MS:
            return None
        step = INTERVAL_MS[m.group(4)]
        if step < 300_000 or step % 300_000:
            return None
        y, mo = int(m.group(5)), int(m.group(6))
        if m.group(2) == 'monthly':
            if m.group(7):
                return None
            start = _month_start(y, mo)
            end = _next_month(start)
        else:
            if not m.group(7):
                return None
            start = dt.date(y, mo, int(m.group(7)))
            end = start + dt.timedelta(days=1)
        a = klines[m.group(3)]
        a = a[(a[:, 0] >= _ms(start)) & (a[:, 0] < _ms(end))]
        if len(a) != (_ms(end) - _ms(start)) // 300_000:
            return None   # not completely covered by the fixtures
        qv = {}
        keys = (a[:, 0] // step).astype(np.int64)
        for k, v, c in zip(keys, a[:, 5], a[:, 4]):
            qv[k] = qv.get(k, 0.0) + v * c
        lines = []
        for row in _resample(a, step).tolist():
            t = int(row[0])
            lines.append(','.join([str(t), repr(row[1]), repr(row[2]), repr(row[3]), repr(row[4]), repr(row[5]),
                                   str(t + step - 1), repr(float(qv[t // step])), '0', repr(row[6]), '0', '0']))
        return _zip(path.rsplit('/', 1)[1].replace('.zip', '.csv'), '\n'.join(lines) + '\n')


# -- the cache ------------------------------------------------------------------------------------

MANIFEST = """
CREATE TABLE IF NOT EXISTS months (
    path       TEXT PRIMARY KEY,   -- relative to the cache directory
    sha256     TEXT NOT NULL,
    bytes      INTEGER NOT NULL,
    rows       INTEGER NOT NULL,
    complete   INTEGER NOT NULL,   -- 1: never downloaded again while the hash matches
    through    TEXT,               -- incomplete months: the last day included
    checked_at TEXT NOT NULL,      -- when the archive was last asked for this month
    used       INTEGER NOT NULL    -- use sequence, for least-recently-used eviction
);
"""


class SymbolCache:
    """Klines and funding for any symbol, from a local cache of the archive (see the module doc)."""

    def __init__(self, root: str, archive: Archive | None = None, clock: Callable[[], dt.datetime] = utcnow,
                 max_bytes: int = 20 * 10 ** 9):
        self.directory = os.path.join(root, 'market')
        self.archive = archive or HttpArchive()
        self.clock = clock
        self.max_bytes = max_bytes
        os.makedirs(self.directory, exist_ok=True)
        self._db = sqlite3.connect(os.path.join(self.directory, 'manifest.sqlite3'), timeout=30,
                                   check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute('PRAGMA journal_mode=WAL')
        self._db.executescript(MANIFEST)
        self._lock = threading.RLock()

    @classmethod
    def from_settings(cls, settings: Settings, archive: Archive | None = None, **kw) -> 'SymbolCache':
        if archive is None:
            archive = FixtureArchive() if settings.market == 'fixtures' else HttpArchive()
        return cls(settings.data_dir, archive, max_bytes=int(settings.cache_max_gb * 10 ** 9), **kw)

    def close(self) -> None:
        self._db.close()

    # -- public

    def bars(self, symbol: str, interval: str, market: str, start: dt.date, end: dt.date) -> Bars:
        """Klines with open time in [start, end), oldest first."""
        self._check(symbol)
        if interval not in INTERVAL_MS:
            raise ValueError(f'interval {interval!r}: expected one of {", ".join(INTERVAL_MS)}')
        if market not in MARKETS:
            raise ValueError(f'market {market!r}: expected spot or perp')
        seg = MARKETS[market]

        def urls(month: dt.date) -> tuple[str, Callable[[dt.date], str]]:
            monthly = f'{BASE_URL}/{seg}/monthly/klines/{symbol}/{interval}/{symbol}-{interval}-{month:%Y-%m}.zip'
            return monthly, lambda d: f'{BASE_URL}/{seg}/daily/klines/{symbol}/{interval}/{symbol}-{interval}-{d.isoformat()}.zip'

        data = self._load(f'{market}/{interval}/{symbol}', start, end, urls, parse_klines, len(BAR_COLUMNS))
        return Bars(symbol=symbol, interval=interval, market=market, data=data)

    def funding(self, symbol: str, start: dt.date, end: dt.date) -> Funding:
        """Perp funding prints with time in [start, end)."""
        self._check(symbol)

        def urls(month: dt.date) -> tuple[str, None]:
            return f'{BASE_URL}/futures/um/monthly/fundingRate/{symbol}/{symbol}-fundingRate-{month:%Y-%m}.zip', None

        return Funding(symbol=symbol, data=self._load(f'funding/{symbol}', start, end, urls, parse_funding, 2))

    def universe(self, limit: int = 50) -> list[str]:
        """USDT spot pairs that also have a USD-M perpetual, by quote volume over the last published
        month, largest first. The ranking is cached per month."""
        month = self._ranking_month()
        path = os.path.join(self.directory, f'universe-{month:%Y-%m}.json')
        ranked = None
        if os.path.exists(path):
            try:
                with open(path, encoding='utf-8') as f:
                    ranked = json.load(f)['ranked']
            except (OSError, ValueError, KeyError):
                ranked = None
        if ranked is None:
            ranked = self._rank(month)
            self._write_atomic(path, json.dumps({'month': f'{month:%Y-%m}', 'ranked': ranked}).encode())
        return [s for s, _ in ranked[:limit]]

    def usage(self) -> int:
        with self._lock:
            return int(self._db.execute('SELECT COALESCE(SUM(bytes), 0) FROM months').fetchone()[0])

    def verify(self) -> list[str]:
        """Paths whose file is missing or does not match its sha256."""
        with self._lock:
            rows = self._db.execute('SELECT path, sha256 FROM months ORDER BY path').fetchall()
        return [r['path'] for r in rows if self._read_verified(r['path'], r['sha256']) is None]

    # -- internals

    @staticmethod
    def _check(symbol: str) -> None:
        if not SYMBOL.match(symbol or ''):
            raise ValueError(f'symbol {symbol!r}: expected upper-case letters and digits, e.g. BTCUSDT')

    def _today(self) -> dt.date:
        return self.clock().astimezone(dt.timezone.utc).date()

    def _ranking_month(self) -> dt.date:
        today = self._today()
        last = dt.date(today.year, today.month, 1) - dt.timedelta(days=1)
        month = dt.date(last.year, last.month, 1)
        if today < _next_month(month) + dt.timedelta(days=SETTLE_DAYS):
            prev = month - dt.timedelta(days=1)
            month = dt.date(prev.year, prev.month, 1)
        return month

    def _rank(self, month: dt.date) -> list[list[Any]]:
        spot = set(self.archive.list('data/spot/daily/klines/'))
        perp = set(self.archive.list('data/futures/um/daily/klines/'))
        pairs = sorted(s for s in spot & perp
                       if SYMBOL.match(s) and s.endswith('USDT') and s[:-4] and s[:-4] not in STABLES)

        def volume(sym: str) -> tuple[str, float | None]:
            blob = self.archive.fetch(f'{BASE_URL}/spot/monthly/klines/{sym}/1d/{sym}-1d-{month:%Y-%m}.zip')
            return sym, (_quote_volume(_zip_csv(blob)) if blob else None)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            vols = [(s, v) for s, v in ex.map(volume, pairs) if v is not None]
        return [[s, v] for s, v in sorted(vols, key=lambda x: (-x[1], x[0]))]

    def _write_atomic(self, path: str, blob: bytes) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.tmp-')
        try:
            with os.fdopen(fd, 'wb') as f:
                f.write(blob)
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def _read_verified(self, rel: str, sha: str) -> np.ndarray | None:
        try:
            with open(os.path.join(self.directory, rel), 'rb') as f:
                blob = f.read()
        except OSError:
            return None
        if hashlib.sha256(blob).hexdigest() != sha:
            return None
        return np.load(io.BytesIO(blob), allow_pickle=False)

    def _next_use(self) -> int:
        return int(self._db.execute('SELECT COALESCE(MAX(used), 0) + 1 FROM months').fetchone()[0])

    def _save(self, rel: str, a: np.ndarray, complete: bool, through: dt.date | None) -> None:
        buf = io.BytesIO()
        np.save(buf, a, allow_pickle=False)
        blob = buf.getvalue()
        self._write_atomic(os.path.join(self.directory, rel), blob)
        with self._lock:
            self._db.execute('INSERT OR REPLACE INTO months VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                             (rel, hashlib.sha256(blob).hexdigest(), len(blob), len(a), int(complete),
                              through.isoformat() if through else None, self.clock().isoformat(), self._next_use()))

    def _month(self, base: str, month: dt.date, urls, parse, width: int) -> np.ndarray:
        rel = f'{base}/{month:%Y-%m}.npy'
        now, today = self.clock(), self._today()
        with self._lock:
            row = self._db.execute('SELECT * FROM months WHERE path = ?', (rel,)).fetchone()
        have = self._read_verified(rel, row['sha256']) if row else None
        if row and have is None:   # missing or corrupt: forget it and download again
            with self._lock:
                self._db.execute('DELETE FROM months WHERE path = ?', (rel,))
            row = None
        month_end = _next_month(month)
        last_day = min(month_end, today) - dt.timedelta(days=1)   # the newest day the archive may have
        through = dt.date.fromisoformat(row['through']) if row and row['through'] else None
        if row and (row['complete'] or (month_end > today and through is not None and through >= last_day) or
                    (now - dt.datetime.fromisoformat(row['checked_at'])).total_seconds() < REFRESH_SECONDS):
            with self._lock:
                self._db.execute('UPDATE months SET used = ? WHERE path = ?', (self._next_use(), rel))
            return have
        monthly_url, daily_url = urls(month)
        settled = today >= month_end + dt.timedelta(days=SETTLE_DAYS)
        if month_end <= today:
            blob = self.archive.fetch(monthly_url)
            if blob is not None:
                a = _dedup(parse(_zip_csv(blob)))
                self._save(rel, a, complete=True, through=month_end - dt.timedelta(days=1))
                return a
            if daily_url is None or (settled and have is None):
                # Funding has no daily files; a settled month with no monthly zip and nothing read
                # before had no trading.
                a = have if have is not None else np.zeros((0, width))
                self._save(rel, a, complete=settled, through=through)
                return a
        elif daily_url is None:    # funding for the current month: monthly files only
            a = np.zeros((0, width))
            self._save(rel, a, complete=False, through=None)
            return a
        parts = [have] if have is not None and len(have) else []
        day = (through + dt.timedelta(days=1)) if through else month
        while day <= last_day:
            blob = self.archive.fetch(daily_url(day))
            if blob is not None:
                parts.append(parse(_zip_csv(blob)))
                through = day
            day += dt.timedelta(days=1)
        a = _dedup(np.concatenate(parts)) if parts else np.zeros((0, width))
        self._save(rel, a, complete=settled, through=through)
        return a

    def _load(self, base: str, start: dt.date, end: dt.date, urls, parse, width: int) -> np.ndarray:
        today = self._today()
        months = [m for m in _months(start, end) if m < today]
        parts = [self._month(base, m, urls, parse, width) for m in months]
        self._evict({f'{base}/{m:%Y-%m}.npy' for m in months})
        a = np.concatenate(parts) if parts else np.zeros((0, width))
        a = a[(a[:, 0] >= _ms(start)) & (a[:, 0] < _ms(end))] if len(a) else a.reshape(0, width)
        return a

    def _evict(self, keep: set[str]) -> None:
        with self._lock:
            total = self.usage()
            if total <= self.max_bytes:
                return
            for r in self._db.execute('SELECT path, bytes FROM months ORDER BY used').fetchall():
                if total <= self.max_bytes:
                    break
                if r['path'] in keep:
                    continue
                try:
                    os.unlink(os.path.join(self.directory, r['path']))
                except FileNotFoundError:
                    pass
                self._db.execute('DELETE FROM months WHERE path = ?', (r['path'],))
                total -= r['bytes']
