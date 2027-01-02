"""When can the fund pay its CEO? The funds of a study (studies.py) again, with other money invested and other pay.

Trading doesn't depend on the costs, and a floor's gain in percent doesn't depend on its size, so a fund doesn't have to
trade again to be seen with more money and another salary. Its daily gain in percent is applied to what is left after
the costs, so money that was paid out no longer earns.

The rule (`live`), for each fund:

  * Hosting and the other running costs are paid every day. The CEO starts on nothing.
  * Every 30 days, pay goes up one step when the profit kept in the fund covers `reserve` months of the running costs and
    the new pay. It goes down to the highest step whose next month the profit covers.
  * The profit is what is left above the money invested, less the tax provision. So pay comes out of profit.
  * The fund closes when it can't cover `close` months of its running costs.
"""
from __future__ import annotations

from typing import Any

import numpy as np

from ..ceo.treasury import MONTH_DAYS
from ..config import PaySettings

STEPS = 4                       # the goal is reached in this many equal steps of pay after tax
CHECK_DAYS = 30
INVESTED = (100_000, 250_000, 500_000, 1_000_000, 2_500_000, 5_000_000)     # after the fund's own starting money


def tax(gross: float, p: PaySettings) -> float:
    """Income tax and levy on a year's salary."""
    tops = [b[0] for b in p.tax_brackets[1:]] + [float('inf')]
    return p.levy * gross + sum(rate * max(0.0, min(gross, top) - over) for (over, rate), top in zip(p.tax_brackets, tops))


def before_tax(net: float, p: PaySettings) -> float:
    """The salary that leaves `net` a year after tax."""
    lo, hi = net, net / (1 - p.levy - max(r for _, r in p.tax_brackets))
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if mid - tax(mid, p) < net else (lo, mid)
    return hi


def live(gains: np.ndarray, invested: float, running: float, pays: list[float], reserve: float, close: float,
         provision: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """`gains`: [fund, day], what a dollar became each day; `running` and `pays`: dollars a month. For each fund: the step
    of pay it ended on (0 when unpaid), or -1 when its profit doesn't cover the running costs; and the money left."""
    bill = running + np.array([0.0, *pays])
    n = len(gains)
    money, step, open_ = np.full(n, float(invested)), np.zeros(n, dtype=int), np.ones(n, dtype=bool)

    def kept() -> np.ndarray:
        profit = money - invested
        return np.where(profit > 0, profit * (1 - provision), profit)

    for d in range(gains.shape[1]):
        money = np.where(open_, money * gains[:, d] - bill[step] / MONTH_DAYS, money)
        open_ &= (money >= close * running) & (money > 0)
        if (d + 1) % CHECK_DAYS == 0:
            k = kept()
            affords = (k[:, None] >= bill[None, 1:]).sum(axis=1)
            higher = np.minimum(step + 1, len(pays))
            step = np.where(k >= reserve * bill[higher], higher, np.minimum(step, affords)) * open_
    return np.where(open_ & (kept() >= 0), step, -1), money


def nothing(goal: float, p: PaySettings, days: int) -> dict[str, Any]:
    return dict(goal=goal, currency=p.currency, usd_rate=p.usd_rate, funds=0, days=days, yearly_gain=None, running_monthly=0.0,
                reserve_months=0.0, steps=[], rows=[])


def answer(trading: np.ndarray, start: float, goal: float, p: PaySettings, running: float, reserve: float, close: float,
           provision: float) -> dict[str, Any]:
    """`trading`: [fund, day], what trading alone made of the `start` money, day 0 first."""
    after = [goal * k / STEPS for k in range(STEPS + 1)]
    gross = [before_tax(x, p) if x else 0.0 for x in after]
    pays = [g * p.usd_rate / 12 for g in gross]
    gains = trading[:, 1:] / trading[:, :-1]
    days = gains.shape[1]
    year = float(np.median(trading[:, -1] / trading[:, 0]) ** (365 / days) - 1)
    steps = [dict(after_tax=round(a, 2), before_tax=round(g, 2), monthly_usd=round(m, 2),
                  needed=round(12 * (running + m) / (year * (1 - provision)), 2) if year > 0 else None)
             for a, g, m in zip(after, gross, pays)]
    rows = []
    for money in sorted({float(start), *(float(x) for x in INVESTED if x > start)}):
        step, left = live(gains, money, running, pays[1:], reserve, close, provision)
        unpaid, _ = live(gains, money, running, [], reserve, close, provision)      # hosting alone: nobody was paid first
        rows.append(dict(invested=money, funds=[int((unpaid >= 0).sum()), *(int((step >= k).sum()) for k in range(1, STEPS + 1))],
                         left=round(float(np.median(left)), 2)))
    return dict(goal=goal, currency=p.currency, usd_rate=p.usd_rate, funds=len(trading), days=days, yearly_gain=round(year, 6),
                running_monthly=round(running, 2), reserve_months=reserve, steps=steps, rows=rows)
