"""The treasury and cost ledger (docs/ceo-plan.md, work package 17). Pure: no I/O, no clock.

Two kinds of money, never added up without saying so:

* **Trading income is paper**: the fund's daily change in equity (fund.py's book, forward paper
  results after the strategies' full fees and funding).
* **Costs are real or configured**: [costs] hosting, salary, compute and other, charged every day at
  monthly / 30.4375; metered LLM tokens and compute on the day they were charged; and a tax
  provision of `tax_provision_rate` times positive calendar-year-to-date income (a provision that
  rests on paper income, released when income falls). Exchange fees are already inside trading
  income; they are shown, where the trades itemise them, and never charged again.

Daily cash flow runs over the fund's days: for each day after the first, net = income - costs.
NAV = the fund's paper equity minus every cost charged so far (including metered costs after the
latest mark). Liquid = NAV: every position is a Binance spot or perpetual position that can be
exited within a day. The solvency reserve is `reserve_months` of expected monthly costs.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from ..config import CostSettings

MONTH_DAYS = 30.4375
WINDOW = 30
SHOWN = 365
METERED = ('tokens', 'compute')


def _d(ts) -> dt.date:
    return ts.astimezone(dt.timezone.utc).date() if isinstance(ts, dt.datetime) else ts


@dataclass
class TreasuryCalc:
    as_of: dt.date | None
    nav: float
    points: list[dict] = field(default_factory=list)      # CashFlowPoint dicts, oldest first
    nav_series: list[tuple[dt.date, float]] = field(default_factory=list)
    lines: list[dict] = field(default_factory=list)
    costs_monthly: float = 0.0
    tax_monthly: float = 0.0
    reserve_months: float = 0.0
    configured: bool = False
    tax_rate: float = 0.0
    notes: list[str] = field(default_factory=list)
    owner_in: float = 0.0                                  # money the owner put in, and took out
    owner_out: float = 0.0

    def window(self) -> list[dict]:
        if self.as_of is None:
            return []
        start = self.as_of - dt.timedelta(days=WINDOW)
        return [p for p in self.points if p['date'] > start]

    def net_by_period(self, n: int) -> list[float]:
        """Net cash flow of the last n 30-day periods, newest first; a period with no day is left out."""
        out = []
        if self.as_of is None:
            return out
        for k in range(n):
            hi = self.as_of - dt.timedelta(days=WINDOW * k)
            lo = hi - dt.timedelta(days=WINDOW)
            xs = [p['net'] for p in self.points if lo < p['date'] <= hi]
            if xs:
                out.append(sum(xs))
        return out

    @property
    def operating_monthly(self) -> float:
        return self.costs_monthly - self.tax_monthly

    def api(self) -> dict:
        w = self.window()
        income = sum(p['income'] for p in w)
        costs = sum(p['costs'] for p in w)
        nav = self.nav
        ok = self.configured and nav > 0
        return dict(
            as_of=self.as_of, nav=round(nav, 2), liquid=round(nav, 2),
            reserve_required=self.reserve_months * self.costs_monthly, reserve_months=self.reserve_months,
            costs=self.lines, costs_monthly=self.costs_monthly, income_30d=round(income, 2),
            costs_30d=round(costs, 2), net_cash_flow_30d=round(income - costs, 2),
            cost_ratio=self.costs_monthly * 12 / nav if ok else None,
            breakeven_return_pct=(self.operating_monthly * 12 / (nav * (1 - self.tax_rate)) * 100) if ok else None,
            cash_flow=self.points[-SHOWN:], paper_note=' '.join(self.notes))


def build(equity, capital: float, costs: CostSettings, charges: list[dict], reserve_months: float,
          fees: dict[dt.date, float] | None = None, now: dt.datetime | None = None,
          schedule: list[tuple[dt.date, CostSettings]] | None = None,
          flows: list[dict] | None = None) -> TreasuryCalc:
    """`equity`: the fund's daily paper equity [(date, value)]; `charges`: metered costs [{ts, kind, usd}];
    `fees`: exchange fees inside trading income by day, or None when the trades don't itemise them.
    `schedule`: the costs from each day on, oldest first, when they changed; `costs` are the ones now.
    `flows`: money the owner put in (+) or took out (-) [{ts, usd}]. Each counts in NAV from its UTC day, as fund
    cash outside the floors; it is never income, and one after the latest mark counts in NAV now."""
    eq = [(_d(d), float(v)) for d, v in equity]
    steps = schedule or [(dt.date.min, costs)]

    def on(d: dt.date) -> CostSettings:
        return next((c for day, c in reversed(steps) if day <= d), costs)

    rate = costs.tax_provision_rate
    by_day: dict[dt.date, float] = {}
    for c in charges:
        if c['kind'] in METERED:
            by_day[_d(c['ts'])] = by_day.get(_d(c['ts']), 0.0) + float(c['usd'])
    as_of = eq[-1][0] if eq else None
    points, nav_series = [], []
    owner = sorted(((_d(f['ts']), float(f['usd'])) for f in flows or []), key=lambda x: x[0])

    def owned(d: dt.date) -> float:
        return sum(u for day, u in owner if day <= d)

    cum_costs = ytd = prov = 0.0
    year = eq[0][0].year if eq else None
    tax_by_day: dict[dt.date, float] = {}
    for i, (d, v) in enumerate(eq):
        if i > 0:
            income = v - eq[i - 1][1]
            if d.year != year:
                year, ytd, prov = d.year, 0.0, 0.0
            ytd += income
            new_prov = on(d).tax_provision_rate * max(ytd, 0.0)
            tax = new_prov - prov
            prov = new_prov
            tax_by_day[d] = tax
            cost = on(d).fixed_monthly / MONTH_DAYS + by_day.get(d, 0.0) + tax
            cum_costs += cost
            points.append(dict(date=d, income=round(income, 6), costs=round(cost, 6), net=round(income - cost, 6)))
        nav_series.append((d, v - cum_costs + owned(d)))
    later = sum(u for d, u in by_day.items() if as_of is None or d > as_of)
    nav = (eq[-1][1] if eq else capital) - cum_costs - later + sum(float(f['usd']) for f in flows or [])

    lo = as_of - dt.timedelta(days=WINDOW) if as_of else None
    in_win = (lambda d: lo < d <= as_of) if as_of else (lambda d: False)
    days_in = [p['date'] for p in points if in_win(p['date'])]

    def fixed_in_window(name: str) -> float:
        """One fixed cost over the window's days, each at the amount that held that day."""
        return sum(getattr(on(d), name) for d in days_in) / MONTH_DAYS

    def metered(kind):
        return [c for c in charges if c['kind'] == kind]

    end = _d(now) if now else as_of
    real_lo = end - dt.timedelta(days=WINDOW) if end else None

    def last_real(kind):
        return sum(float(c['usd']) for c in metered(kind) if end and real_lo < _d(c['ts']) <= end) if end else 0.0

    def charged_in_window(kind):
        return sum(float(c['usd']) for c in metered(kind) if as_of and in_win(_d(c['ts'])))

    lines = []
    for kind, label in (('hosting', 'Hosting'), ('salary', 'CEO salary'), ('other', 'Other fixed costs')):
        lines.append(dict(kind=kind, label=label, monthly=getattr(costs, f'{kind}_monthly'),
                          last_30d=round(fixed_in_window(f'{kind}_monthly'), 2), source='config'))
    comp_metered = metered('compute')
    if comp_metered:
        comp_m = max(costs.compute_monthly, last_real('compute'))
        lines.append(dict(kind='compute', label='Compute', monthly=round(comp_m, 2),
                          last_30d=round(fixed_in_window('compute_monthly') + charged_in_window('compute'), 2),
                          source='metered'))
    else:
        comp_m = costs.compute_monthly
        lines.append(dict(kind='compute', label='Compute (estimate)', monthly=comp_m,
                          last_30d=round(fixed_in_window('compute_monthly'), 2), source='estimate'))
    if metered('tokens'):
        tok_m = last_real('tokens')
        lines.append(dict(kind='tokens', label='LLM tokens (metered)', monthly=round(tok_m, 2),
                          last_30d=round(charged_in_window('tokens'), 2), source='metered'))
    else:
        tok_m = costs.tokens_monthly_budget
        lines.append(dict(kind='tokens', label='LLM tokens (budget, nothing metered yet)', monthly=tok_m,
                          last_30d=0.0, source='estimate'))
    tax_30 = sum(t for d, t in tax_by_day.items() if in_win(d))
    lines.append(dict(kind='tax_provision', label=f'Tax provision ({rate:.0%} of positive income, paper; not tax advice)',
                      monthly=round(tax_30, 2), last_30d=round(tax_30, 2), source='estimate'))
    notes = ['Costs are real or configured money; trading income is paper (what the strategies would have earned '
             'live). NAV is paper equity minus every cost charged.']
    if fees is not None:
        fee_30 = sum(u for d, u in fees.items() if in_win(_d(d)))
        lines.append(dict(kind='exchange_fees', label='Exchange fees (inside trading income, not added again)',
                          monthly=round(fee_30, 2), last_30d=round(fee_30, 2), source='trades'))
        notes.append('Exchange fees are itemised from the seed trials\' trades in proportion to what the fund held; '
                     'lab strategies\' fees and funding payments are inside their equity but not itemised.')
    else:
        notes.append('Exchange fees and funding are inside trading income and are not itemised.')
    costs_monthly = costs.fixed_monthly - costs.compute_monthly + comp_m + tok_m + max(tax_30, 0.0)
    if not costs.configured:
        notes.append('No costs are entered in [costs] yet, so nothing is charged.')
    elif len(steps) > 1:
        notes.append('A change to your costs counts from the day you saved it; earlier days keep what they were charged.')
    if as_of is None:
        notes.append('No forward day yet: nothing has been earned or charged.')
    if later:
        notes.append(f'${later:,.2f} of metered costs were charged after the latest mark ({as_of}); they reduce NAV '
                     'and join the daily cash flow when that day is marked.')
    return TreasuryCalc(as_of=as_of, nav=nav, points=points, nav_series=nav_series, lines=lines,
                        costs_monthly=costs_monthly, tax_monthly=max(tax_30, 0.0), reserve_months=float(reserve_months),
                        configured=costs.configured, tax_rate=rate, notes=notes,
                        owner_in=sum(u for _, u in owner if u > 0), owner_out=-sum(u for _, u in owner if u < 0))
