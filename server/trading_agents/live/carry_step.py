"""Step-by-step funding carry (vendor/velez_research/carry/paper_carry.py `replay`), one day at a time.

The position is fixed: long spot and short perp on each coin, `notional_per_coin` of the capital
each, opened at the close of the day before the trial start. Each day adds the basis drift and the
day's funding on each leg, in the order `replay` adds them. Days are complete and consecutive: a day
with a missing close, or a skipped day, is refused, as `replay` stops at the first gap.

The archive publishes funding monthly, so recent days use estimated funding. `revise_funding` puts in
the published values and re-marks from the first revised day, from the inputs kept in the state (one
row per day of the trial, a few kilobytes for 90 days).
"""
from __future__ import annotations

import datetime as dt

from .common import CAPITAL
from .vendored import carry as _carry

C = _carry()


def days_from_series(series: dict, coins) -> list[dict]:
    """Step inputs from recorded series ({coin: {'spot': {day: close}, 'perp': ..., 'fund': {day: [v, est]}}})."""
    dates = sorted(set().union(*(series[c]['spot'] for c in coins)))
    return [{'date': d, 'coins': {c: {'spot': series[c]['spot'].get(d), 'perp': series[c]['perp'].get(d),
                                      'fund': series[c]['fund'].get(d)} for c in coins}} for d in dates]


class CarryStepper:
    engine = 'carry'

    def __init__(self, trial_id: str, candidate: dict, state: dict | None = None):
        self.trial_id = trial_id
        self.cand = candidate
        self.coins = list(candidate['coins'])
        self.npc = float(candidate['notional_per_coin'])
        self.start = dt.date.fromisoformat(candidate['trial_start'])
        self.prev = self.start - dt.timedelta(days=1)
        self.cost = dict(zip(self.coins, C.cost_per_notional(self.coins)))
        s = state or {}
        self.entry = s.get('entry')        # {coin: [spot, perp]} at the close of the day before the start
        self.days = [list(r) for r in s.get('days', [])]   # [date, {coin: [spot, perp, fund, est]}]
        self.eq = s.get('eq')
        self.equity = [list(p) for p in s.get('equity', [])]
        self.bench = [list(p) for p in s.get('bench', [])]
        self.est_days = s.get('est_days', 0)

    # -- state

    def to_state(self) -> dict:
        return dict(trial_id=self.trial_id, entry=self.entry, days=self.days, eq=self.eq, equity=self.equity,
                    bench=self.bench, est_days=self.est_days)

    @classmethod
    def from_state(cls, candidate: dict, state: dict) -> CarryStepper:
        return cls(state['trial_id'], candidate, state)

    # -- stepping

    def _legs(self, day):
        legs = {}
        for c in self.coins:
            x = day['coins'].get(c) or {}
            if not (x.get('spot') and x.get('perp')):
                raise ValueError(f"{self.trial_id}: {day['date']} has no {c} spot or perp close yet")
            f = x.get('fund')
            f, est = (0.0, True) if f is None else (f[0], f[1])
            legs[c] = [float(x['spot']), float(x['perp']), float(f), bool(est)]
        return legs

    def step(self, day: dict) -> list[dict]:
        """One complete UTC day: {'date': 'YYYY-MM-DD', 'coins': {coin: {'spot', 'perp', 'fund': [v, est]}}}."""
        d = dt.date.fromisoformat(day['date'])
        if self.entry is None:
            if d < self.prev:
                return []                                 # before the trial: nothing to keep
            if d > self.prev:
                raise ValueError(f'{self.trial_id}: first day must be {self.prev}, the day before the start')
            legs = self._legs(day)
            self.entry = {c: legs[c][:2] for c in self.coins}
            self.equity = [[self.prev.isoformat(), CAPITAL]]
            self.bench = [[self.prev.isoformat(), CAPITAL]] if 'BTC' in self.coins else []
            self.eq = float(CAPITAL - self._entry_fee())
            first = dict(type='mark', trial_id=self.trial_id, date=self.prev.isoformat(), equity=CAPITAL,
                         benchmark=CAPITAL if self.bench else None)
            return [first] + [dict(type='trade', trial_id=self.trial_id, index=i, trade=t)
                              for i, t in enumerate(self.trades())]
        want = dt.date.fromisoformat(self.equity[-1][0]) + dt.timedelta(days=1)
        if d != want:
            raise ValueError(f'{self.trial_id}: expected {want}, got {d}')
        legs = self._legs(day)
        self.days.append([day['date'], legs])
        return [self._mark(len(self.days) - 1)]

    def _entry_fee(self):
        return sum(self.npc * CAPITAL * self.cost[c] for c in self.coins)

    def _mark(self, i):
        date, legs = self.days[i]
        last = self.entry if i == 0 else self.days[i - 1][1]
        pnl = 0.0
        for c in self.coins:
            s0, p0 = last[c][:2]
            s1, p1, f, est = legs[c]
            self.est_days += est
            n = self.npc * CAPITAL
            pnl += n * ((s1 / s0 - 1) - (p1 / p0 - 1)) + n * f
        self.eq = float(self.eq + pnl)
        mark = [date, round(float(self.eq), 2)]
        bench = None
        if 'BTC' in self.coins:
            bench = [date, round(float(CAPITAL * legs['BTC'][0] / self.entry['BTC'][0]), 2)]
        if i + 1 < len(self.equity):                     # re-marking an existing day
            self.equity[i + 1] = mark
            if bench:
                self.bench[i + 1] = bench
        else:
            self.equity.append(mark)
            if bench:
                self.bench.append(bench)
        return dict(type='mark', trial_id=self.trial_id, date=date, equity=mark[1],
                    benchmark=bench[1] if bench else None)

    def revise_funding(self, revised: dict) -> list[dict]:
        """Replace funding ({date: {coin: [value, estimated]}}) and re-mark from the first changed day.

        Returns one `mark` change per re-marked day.
        """
        first = None
        for i, (date, legs) in enumerate(self.days):
            for c, (v, est) in revised.get(date, {}).items():
                if c in legs:
                    legs[c][2], legs[c][3] = float(v), bool(est)
                    first = i if first is None else first
        if first is None:
            return []
        self.eq = float(CAPITAL - self._entry_fee())
        self.est_days = 0
        out = []
        for i in range(len(self.days)):
            m = self._mark(i)
            if i >= first:
                out.append(m)
        return out

    # -- views

    def marks(self) -> list:
        return [list(p) for p in self.equity]

    def trades(self) -> list[dict]:
        if self.entry is None:
            return []
        cap = CAPITAL
        return [dict(entry_time=f'{self.prev.isoformat()}T23:59:00Z', exit_time=None, side='long spot / short perp',
                     entry_price=self.entry[c][0], exit_price=None, notional=self.npc * cap,
                     fee=round(self.npc * cap * self.cost[c] * 2, 2), pnl=None) for c in self.coins]

    def position(self) -> dict | None:
        if self.entry is None:
            return None
        return dict(trial_id=self.trial_id, date=self.equity[-1][0], equity=round(float(self.eq), 2),
                    legs={c: dict(notional=self.npc * CAPITAL, entry_spot=self.entry[c][0],
                                  entry_perp=self.entry[c][1]) for c in self.coins},
                    estimated_funding_prints=int(self.est_days) * 3)

    def to_run(self) -> dict | None:
        """The velez-run/v1 document `paper_carry.replay` gives for the same days, or None before the first day."""
        if len(self.equity) < 2:
            return None
        cand, coins = self.cand, self.coins
        run = dict(schema='velez-run/v1', strategy=cand['name'],
                   description='Forward paper trial: long spot / short perp on ' + ', '.join(coins) +
                               ', fixed notional, frozen ' + cand['trial_start'] + '. Only data after the freeze. ' +
                               cand.get('why', ''),
                   config=dict(engine='carry', coins=coins, notional_per_coin=self.npc, spot_fee=C.SPOT_FEE,
                               perp_fee=C.PERP_FEE, slip_major=C.SLIP_MAJOR, slip_alt=C.SLIP_ALT,
                               estimated_funding_prints=int(self.est_days) * 3),
                   window=dict(kind='forward', start=self.prev.isoformat(), end=self.equity[-1][0]),
                   start_capital=CAPITAL, equity=self.marks(), trades=self.trades(), trials=1)
        if cand.get('caveat'):
            run['caveat'] = cand['caveat']
        if self.bench:
            run['benchmark'] = dict(name='BTC buy-and-hold', equity=[list(p) for p in self.bench])
        return run
