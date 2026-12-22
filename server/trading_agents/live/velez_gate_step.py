"""Step-by-step `velez_gate` engine (vendor/velez_research/realdata/velez_gate.py), one bar at a time.

The batch engine builds every input over the whole history (`prepare`: `build_features` and
`regimes`), then `_sim` walks the bars from the trial start. Here `Features` keeps what those array
functions need from the past (EMAs, the last 30 days of closes, the last day of ETH closes, the last
nine funding prints, the regime momentum) and gives bar i's inputs from bar i alone, and
`VelezGateStepper` carries `_sim`'s loop state (cash, side, entry, notional, bars held) from one bar
to the next. Every float operation is done in the order the vendored code does it; where numpy's
vectorised routine and the math module can disagree in the last bit (log1p, the 9-print funding sum),
the numpy routine is called. The tests check each piece against the vendored functions.

The bar size comes from the candidate (`bar`), not from VELEZ_BAR, so steppers for different bar
sizes can live in one process.

Funding prints and ETH bars must arrive in time order, no later than the BTC bar they precede. A
print that arrives after its bar has been stepped (Binance publishes funding monthly) changes inputs
that are already used: `step` raises `LateInput`, and the trial has to be rebuilt from its history.
"""
from __future__ import annotations

import math

import numpy as np

from .common import CAPITAL, day_ms, describe, iso_day, iso_time
from .vendored import velez_gate as _vg

PER = {'5m': 1, '1h': 12, '1d': 288}
SUPPORTED = ('flow', 'funding', 'cross', 'slow')
ONES9 = np.ones(9)


class LateInput(ValueError):
    """An input older than what the stepper has already used."""


def hourly_inputs(btc5m, eth5m, funding, bar='1h') -> list[dict]:
    """Step inputs from 5m bars: one dict per BTC bar of size `bar`.

    {'btc': [t, o, h, l, c, v, taker_buy_v], 'eth': [rows since the previous bar], 'funding': [[t, rate], ...]}
    Bars are `velez_gate.resample`; each ETH bar and funding print goes with the first BTC bar at or after it.
    """
    vg = _vg()
    k = PER[bar]
    btc = vg.resample(np.asarray(btc5m), k)
    eth = vg.resample(np.asarray(eth5m), k)
    f = np.asarray(funding)
    out, j, q = [], 0, 0
    for row in btc:
        t = row[0]
        e0, f0 = j, q
        while j < len(eth) and eth[j, 0] <= t:
            j += 1
        while q < len(f) and f[q, 0] <= t:
            q += 1
        out.append({'btc': row.tolist(), 'eth': eth[e0:j].tolist(), 'funding': f[f0:q].tolist()})
    return out


def _clip(x):
    return min(1.0, max(-1.0, x))


class Features:
    """`build_features` and `regimes` for one bar at a time ('flow', 'funding', 'cross', 'slow')."""

    def __init__(self, names, bar='1h', state=None):
        bad = [n for n in names if n not in SUPPORTED]
        if bad:
            raise NotImplementedError(f'no step-by-step version of the {bad} inputs')
        self.names = list(names)
        self.per = PER[bar]
        self.day = 288 // self.per
        self.labels = []
        if 'flow' in names:
            self.labels += ['taker_buy_share_bar', 'taker_buy_share_1h', 'volume_vs_1d']
        if 'funding' in names:
            self.labels += ['funding_last', 'funding_3d']
        if 'cross' in names:
            self.labels += ['eth_ret_1h', 'eth_ret_1d', 'ethbtc_ret_1d']
        if 'slow' in names:
            self.labels += ['btc_ret_1d', 'btc_ret_7d', 'btc_ret_30d']
        self.keep = self.day * 30 + 1           # closes: 30-day return, regimes and the simulator's 10-bar return
        s = state or {}
        self.n = s.get('n', 0)                  # bars seen since the start of the data
        self.last_t = s.get('last_t')
        self.closes = list(s.get('closes', []))
        self.mom = s.get('mom', 0.0)
        self.ema_r = s.get('ema_r')
        self.ema_lv = s.get('ema_lv')
        self.eth_t = s.get('eth_t')
        self.eth_c = s.get('eth_c')
        self.ec = list(s.get('ec', []))
        self.ratio = list(s.get('ratio', []))
        self.fund_t = s.get('fund_t')
        self.fund = list(s.get('fund', []))     # rates of the last nine settled prints
        self.fund_cum = s.get('fund_cum', 0.0)

    def to_state(self):
        return dict(n=self.n, last_t=self.last_t, closes=self.closes, mom=self.mom, ema_r=self.ema_r,
                    ema_lv=self.ema_lv, eth_t=self.eth_t, eth_c=self.eth_c, ec=self.ec, ratio=self.ratio,
                    fund_t=self.fund_t, fund=self.fund, fund_cum=self.fund_cum)

    def check(self, bar):
        """Raise LateInput (or ValueError) before anything changes if `bar` cannot follow what came before."""
        t = bar['btc'][0]
        if self.last_t is not None and t <= self.last_t:
            raise LateInput(f'bar at {iso_time(t)} is not after {iso_time(self.last_t)}')
        prev = self.eth_t
        for row in bar.get('eth', ()):
            if prev is not None and row[0] <= prev:
                raise LateInput(f'ETH bar at {iso_time(row[0])} is not after {iso_time(prev)}')
            if row[0] > t:
                raise ValueError(f'ETH bar at {iso_time(row[0])} is after the BTC bar at {iso_time(t)}')
            prev = row[0]
        prev = self.fund_t
        for p in bar.get('funding', ()):
            if prev is not None and p[0] <= prev:
                raise LateInput(f'funding print at {p[0]} is not after {prev}')
            if self.last_t is not None and p[0] <= self.last_t:
                raise LateInput(f'funding print at {p[0]} is for a bar already stepped')
            if p[0] > t:
                raise ValueError(f'funding print at {p[0]} is after the bar at {iso_time(t)}')
            prev = p[0]
        if 'cross' in self.names and self.eth_c is None and not bar.get('eth'):
            raise ValueError('no ETH bar at or before the first BTC bar')

    def update(self, bar):
        """Bar i's regime and extra inputs (X[i] of `build_features`), in label order."""
        self.check(bar)
        t, o, h, l, c, v, tb = (float(x) for x in bar['btc'][:7])
        i, cl, day = self.n, self.closes, self.day
        for row in bar.get('eth', ()):
            self.eth_t, self.eth_c = row[0], float(row[4])
        for p in bar.get('funding', ()):
            self.fund_t = p[0]
            self.fund.append(float(p[1]))
            del self.fund[:-9]
            if len(self.fund) == 9:     # the full-overlap term of np.convolve(f, ones(9), 'full')
                self.fund_cum = float(np.convolve(np.array(self.fund), ONES9, 'full')[8])
            else:
                s = 0.0
                for x in self.fund:
                    s += x
                self.fund_cum = s

        # regimes(): MarketSignalProcessor default genome
        tr = (c - cl[-1]) / max(cl[-1], 1.0) if i >= 1 else 0.0
        self.mom = self.mom * 0.85 + tr * (1 - 0.85)
        lbr = (c - cl[-7]) / cl[-7] if i - 7 >= 0 else tr
        rg = (h - l) / o
        bl = lbr * (1 - 0.3) + self.mom * 0.3
        trend, bt = 0.005, 0.005 * 2.0
        if rg > bt * 1.5:
            r = 4
        elif abs(bl) > bt:
            r = 3
        elif bl > trend:
            r = 1
        elif bl < -trend:
            r = 2
        elif abs(bl) < 0.002:
            r = 5
        else:
            r = 0

        x = []
        if 'flow' in self.names:
            ratio = tb / max(v, 1e-12) if v > 0 else 0.5
            x.append(_clip((ratio - 0.5) * 4))
            a = 2 / (max(12 // self.per, 1) + 1)
            self.ema_r = a * ratio + (1 - a) * (ratio if self.ema_r is None else self.ema_r)
            x.append(_clip((self.ema_r - 0.5) * 8))
            lv = float(np.log1p(np.float64(v)))
            a = 2 / (day + 1)
            self.ema_lv = a * lv + (1 - a) * (lv if self.ema_lv is None else self.ema_lv)
            x.append(_clip((lv - self.ema_lv) / 1.0 / 2))
        if 'funding' in self.names:
            rate = self.fund[-1] if self.fund else 0.0
            x.append(_clip(rate / 0.0005))
            x.append(_clip(self.fund_cum / 0.003))
        if 'cross' in self.names:
            ec = self.eth_c
            k1 = max(12 // self.per, 1)
            self.ec.append(ec)
            self.ratio.append(ec / c)
            del self.ec[:-(day + 1)], self.ratio[:-(day + 1)]
            x.append(_clip((ec / self.ec[-1 - k1] - 1 if i >= k1 else 0.0) * 20))
            x.append(_clip((ec / self.ec[-1 - day] - 1 if i >= day else 0.0) * 5))
            x.append(_clip((self.ratio[-1] / self.ratio[-1 - day] - 1 if i >= day else 0.0) * 10))
        if 'slow' in self.names:
            x.append(_clip((c / cl[-day] - 1 if i >= day else 0.0) * 5))
            x.append(_clip((c / cl[-day * 7] - 1 if i >= day * 7 else 0.0) * 2))
            x.append(_clip(c / cl[-day * 30] - 1 if i >= day * 30 else 0.0))

        cl.append(c)
        del cl[:-self.keep]
        self.n += 1
        self.last_t = t
        return r, x


class VelezGateStepper:
    engine = 'velez_gate'

    def __init__(self, trial_id: str, candidate: dict, state: dict | None = None):
        vg = _vg()
        self.trial_id = trial_id
        self.cand = candidate
        self.bar = candidate['bar']
        self.day = 288 // PER[self.bar]
        self.fee, self.slip, self.lev = float(candidate['fee']), float(candidate['slip']), float(candidate['lev'])
        self.start_ms = day_ms(candidate['trial_start'])
        s = state or {}
        self.features = Features(vg.feature_names(candidate['features']), self.bar, s.get('features'))
        nx = len(self.features.labels)
        g = [float(w) for w in candidate['genome']]
        if len(g) != vg.genome_len(nx):
            raise ValueError(f'{trial_id}: genome has {len(g)} weights, {vg.genome_len(nx)} expected')
        nb, nh, nout = vg.NB, vg.NH, vg.NOUT
        self.nin = nin = nb + nx
        self.w_in = [[g[i * nh + k] for i in range(nin)] for k in range(nh)]
        base = nin * nh
        self.w_out = [[g[base + k * nout + m] for k in range(nh)] for m in range(nout)]
        p = g[base + nh * nout:]
        lo, hi = [float(x) for x in vg.LO], [float(x) for x in vg.HI]
        self.et = lo[0] + (hi[0] - lo[0]) / (1 + math.exp(-p[0]))
        self.xt = lo[1] + (hi[1] - lo[1]) / (1 + math.exp(-p[1]))
        self.sl = lo[2] + (hi[2] - lo[2]) / (1 + math.exp(-p[2]))
        self.to = int(lo[3] + (hi[3] - lo[3]) / (1 + math.exp(-p[3])))
        self.started = s.get('started', False)
        self.a_t, self.a_c = s.get('a_t'), s.get('a_c')   # time and close of the trial's first bar
        self.k = s.get('k', 0)                            # bars stepped since the trial start
        self.port = s.get('port', CAPITAL)
        self.side = s.get('side', 0)
        self.op = s.get('op', 0.0)
        self.notional = s.get('notional', 0.0)
        self.held = s.get('held', 0)
        self.efee = s.get('efee', 0.0)
        self.feesum = s.get('feesum', 0.0)
        # [entry k, entry t, side, entry price, notional, entry fee, exit k, exit t, exit price, fee, pnl]
        self.log = [list(r) for r in s.get('log', [])]
        self.days = [list(r) for r in s.get('days', [])]  # [date, equity, benchmark] at each day's last bar
        self.last = s.get('last')                         # [t, close] of the newest bar
        self.signal = None                                # the newest entry signal, traded past +-self.et

    # -- state

    def to_state(self) -> dict:
        return dict(trial_id=self.trial_id, features=self.features.to_state(), started=self.started, a_t=self.a_t,
                    a_c=self.a_c, k=self.k, port=self.port, side=self.side, op=self.op, notional=self.notional,
                    held=self.held, efee=self.efee, feesum=self.feesum, log=self.log, days=self.days,
                    last=self.last)

    @classmethod
    def from_state(cls, candidate: dict, state: dict) -> VelezGateStepper:
        return cls(state['trial_id'], candidate, state)

    # -- stepping

    def warm_up(self, bars) -> None:
        """Feed history once; only the last 30 days of closes and the running inputs are kept."""
        for b in bars:
            self.step(b)

    def step(self, bar: dict) -> list[dict]:
        """One bar (see `hourly_inputs`). Returns the changes it caused: day marks and trades."""
        r, X = self.features.update(bar)
        t, price = bar['btc'][0], float(bar['btc'][4])
        self.last = [t, price]
        if not self.started:
            if t < self.start_ms:
                return []
            self.started, self.a_t, self.a_c, self.k = True, t, price, 0
        return self._sim(t, price, r, X)

    def _sim(self, t, price, r, X):
        changes = []
        cl = self.features.closes                         # cl[-1] is this bar's close
        side, op, port = self.side, self.op, self.port
        if side != 0:
            self.held += 1
        upnl = (price - op) / op * side if side != 0 else 0.0
        x = [1.0, _clip(price / cl[-4] - 1), _clip(price / cl[-11] - 1),
             1.0 if r == 1 else 0.0, 1.0 if r == 2 else 0.0, 1.0 if r == 0 else 0.0, 1.0 if r == 3 else 0.0,
             1.0 if side != 0 else 0.0, _clip(port / CAPITAL - 1), _clip(upnl)] + X
        hid = []
        for w in self.w_in:
            s = 0.0
            for i in range(self.nin):
                s += w[i] * x[i]
            hid.append(math.tanh(s))
        out = []
        for w in self.w_out:
            s = 0.0
            for k, hk in enumerate(hid):
                s += w[k] * hk
            out.append(math.tanh(s))
        self.signal = out[0]
        if side == 0:
            s = 0
            if out[0] > self.et:
                s = 1
            elif out[0] < -self.et:
                s = -1
            if s != 0 and port > 10:
                size = 1 / (1 + math.exp(-out[2])) * 0.40 + 0.05
                self.side = s
                self.op = price * (1 + self.slip * s)
                self.held = 0
                self.notional = port * size * self.lev
                f = self.notional * self.fee
                self.port = port - f
                self.feesum += f
                self.efee = f
                self.log.append([self.k, t, s, self.op, self.notional, f, None, None, None, None, None])
                changes.append(self._trade_change(len(self.log) - 1))
        else:
            if out[1] > self.xt or upnl < -self.sl or self.held >= self.to or (side == 1 and r == 2) or \
                    (side == -1 and r == 1):
                notional = self.notional
                fill = price * (1 - self.slip * side)
                net = notional * (fill - op) / op * side - notional * self.fee
                self.port = port + net
                self.feesum += notional * self.fee
                rec = self.log[-1]
                rec[6:] = [self.k, t, fill, self.efee + notional * self.fee, net - self.efee]
                self.side, self.notional = 0, 0.0
                if self.port <= 0:
                    self.port = 0.0
                changes.append(self._trade_change(len(self.log) - 1))
        if self.k % self.day == self.day - 1:
            eq = max(self._mtm(price), 0.0)
            date = iso_day(t)
            bench = round(CAPITAL * float(price / self.a_c), 2)
            self.days.append([date, eq, bench])
            changes.append(dict(type='mark', trial_id=self.trial_id, date=date, equity=round(float(eq), 2),
                                benchmark=bench))
        self.k += 1
        return changes

    def _mtm(self, price):
        return self.port + (self.notional * (price - self.op) / self.op * self.side if self.side != 0 else 0.0)

    # -- views

    def _trade(self, rec, upto=None):
        k_in, t_in, side, op, notional, _, k_out, t_out, fill, fee, pnl = rec
        open_ = k_out is None or (upto is not None and k_out >= upto)
        return dict(entry_time=iso_time(t_in), exit_time=None if open_ else iso_time(t_out),
                    side='long' if side > 0 else 'short', entry_price=round(float(op), 2),
                    exit_price=None if open_ else round(float(fill), 2), notional=round(float(notional), 2),
                    fee=round(float(fee), 2) if not open_ else round(float(notional * self.fee), 2),
                    pnl=None if open_ else round(float(pnl), 2))

    def _trade_change(self, index):
        return dict(type='trade', trial_id=self.trial_id, index=index, trade=self._trade(self.log[index]))

    def trades(self) -> list[dict]:
        """Every trade so far, including any opened or closed since the last whole day."""
        return [self._trade(r) for r in self.log]

    @staticmethod
    def _dedup(points):
        out = {}
        for d, v in points:
            out[d] = v
        return [[d, v] for d, v in out.items()]

    def marks(self) -> list:
        """Daily marks after fees (the run's equity), one per whole day since the trial start."""
        if not self.started:
            return []
        return self._dedup([[iso_day(self.a_t), CAPITAL]] + [[d, round(float(e), 2)] for d, e, _ in self.days])

    def position(self) -> dict | None:
        """Intraday state at the newest bar: open position, unrealised P&L and equity marked at its close."""
        if not self.started:
            return None
        t, price = self.last
        open_ = self.side != 0
        return dict(trial_id=self.trial_id, time=iso_time(t), close=price,
                    side=('long' if self.side > 0 else 'short') if open_ else None,
                    entry_price=self.op if open_ else None, notional=self.notional if open_ else None,
                    bars_held=self.held if open_ else None,
                    unrealised_pnl=self.notional * (price - self.op) / self.op * self.side if open_ else 0.0,
                    cash=self.port, equity=max(self._mtm(price), 0.0), fees_paid=self.feesum)

    def to_run(self) -> dict | None:
        """The velez-run/v1 document `paper.py one` writes from the same bars (whole days only), or None
        before two whole days."""
        days = self.k // self.day if self.started else 0
        if days < 2:
            return None
        c = self.cand
        marks = self.days[:days]
        start = iso_day(self.a_t)
        equity = [[start, CAPITAL]] + [[d, round(float(e), 2)] for d, e, _ in marks] + \
                 [[marks[-1][0], round(float(marks[-1][1]), 2)]]
        bench = [[start, CAPITAL]] + [[d, b] for d, _, b in marks] + [[marks[-1][0], marks[-1][2]]]
        upto = days * self.day
        trades = [self._trade(r, upto) for r in self.log if r[0] < upto]
        run = {'schema': 'velez-run/v1', 'strategy': c['name'], 'description': describe(c),
               'config': dict(dict(features=c['features'], frozen_on=c['frozen_on']), fee=self.fee, slip=self.slip,
                              lev=self.lev, bar=self.bar),
               'window': {'kind': 'forward', 'start': start, 'end': marks[-1][0]},
               'start_capital': CAPITAL, 'equity': self._dedup(equity),
               'benchmark': {'name': 'BTC buy-and-hold', 'equity': self._dedup(bench)},
               'trades': trades, 'trials': None}
        run['trial'] = dict(start=c['trial_start'], planned_days=c['trial_days'], frozen_on=c['frozen_on'])
        return run
