"""`ctx.ceo`: the service behind the CEO's endpoints (docs/ceo-plan.md, work packages 17 to 20 and 24).

It reads the fund's book (pool.FundService) and the [costs] and [ceo] settings, and keeps its own SQLite
file ([ceo] db; ceo/store.py), opened on first use, so a server that never asks for the CEO's view writes
nothing. With the lab off it works on the seed strategies alone.

* treasury():  ceo/treasury.py over the fund's paper equity, the metered charges and the solvency reserve
* runway():    the latest stored forecast (ceo/runway.py) and earlier ones; a forecast is run and stored
               when none exists for the current UTC day or the fund has a newer daily mark than the last run
* headline():  the five indicators (ceo/headline.py); refreshes today's snapshot, the directive breaches and
               the alerts first, so a critical alert is on the headline the moment it holds
* directives, issue, revoke: ceo/directives.py; the policy they make is what the book, the floor risk
               manager and the lab read
* fund_start(), start_again(): ceo/fresh_start.py, the fund from new amounts and another day
* charge(), within_budget(): the meter for real costs (LLM tokens, compute) and the cost_budget check
* run():       the background task: forecast after each daily mark, breaches and alerts every
               [ceo] check_seconds
"""
from __future__ import annotations

import asyncio
import datetime as dt
import logging
import math
import os
import threading
from typing import Any, Callable

from . import directives as D
from . import fresh_start as FS
from . import glossary as G
from . import headline as H
from . import owner as O
from . import overnight as NT
from .. import fund as B
from . import runway as R
from . import treasury as TR
from .store import CeoStore

log = logging.getLogger(__name__)

RUNS_SHOWN = 60
METER_KINDS = ('tokens', 'compute')
PAPER_NOTE = ('Costs are real or configured money; trading income is paper: what the strategies would have earned '
              'live on recorded public market data. Until there is real capital, the runway answers "if paper '
              'results were real and continued as the evidence suggests, how long until the fund cannot cover its '
              'costs?".')


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class CeoService:
    def __init__(self, ctx: Any, clock: Callable[[], dt.datetime] = utcnow):
        self.ctx, self.clock = ctx, clock
        self._store: CeoStore | None = None
        self._lock = threading.RLock()
        self._policy: D.Policy | None = None
        self._policy_key: Any = None

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    @property
    def settings(self):
        return self.ctx.settings

    @property
    def store(self) -> CeoStore:
        with self._lock:
            if self._store is None:
                self._store = CeoStore(self.settings.ceo_db)
            return self._store

    def close(self) -> None:
        if self._store is not None:
            self._store.close()
            self._store = None

    def _opened(self) -> bool:
        return self._store is not None or os.path.exists(self.settings.ceo_db)

    # -- the policy

    def policy(self) -> D.Policy:
        """The directives as the book, the floor risk manager and the lab read them. Without the file there
        are no directives, and nothing is written."""
        with self._lock:
            c = self.settings.costs
            form = getattr(self.ctx, 'form', None)
            if not self._opened():
                return D.Policy([], fixed_daily=c.fixed_monthly / TR.MONTH_DAYS, monthly_costs=c.fixed_monthly,
                                prior_days=self.settings.ceo.prior_days,
                                prior_vol_annual=self.settings.ceo.prior_vol_annual,
                                prior_edge_annual=self.settings.ceo.prior_edge_annual)
            key = (self.store.version, c)
            if self._policy is None or key != self._policy_key:
                ds = D.listing(self.store, self.clock())
                self._policy = D.Policy(ds, fixed_daily=c.fixed_monthly / TR.MONTH_DAYS,
                                        monthly_costs=c.fixed_monthly + c.tokens_monthly_budget,
                                        prior_days=self.settings.ceo.prior_days,
                                        prior_vol_annual=self.settings.ceo.prior_vol_annual,
                                        prior_edge_annual=self.settings.ceo.prior_edge_annual,
                                        steps=[(d, self._dated(s)) for d, s in form.steps]
                                        if form is not None and form.changed else [])
                self._policy_key = key
            return self._policy

    @staticmethod
    def _dated(s: Any) -> dict[str, float]:
        """The settings that count from the day they were saved, as the policy reads them."""
        return dict(fixed_daily=s.costs.fixed_monthly / TR.MONTH_DAYS,
                    monthly_costs=s.costs.fixed_monthly + s.costs.tokens_monthly_budget,
                    max_trial_drawdown=s.max_trial_drawdown, max_floor_drawdown=s.max_floor_drawdown,
                    max_gross_leverage=s.max_gross_leverage)

    def settings_changed(self, message: str | None, forecast: bool) -> None:
        """A settings form was saved: log it, give the floor its limits and, when costs or alert settings
        changed, forecast the runway again. No message: nothing differs."""
        with self._lock:
            self.apply_limits()
            if message is None:
                return
            self._event('settings_changed', message, self.clock())
            if forecast:
                self.maybe_forecast(force=True)

    def lab_barred(self, room: str, floor: str | None, family: str, at: dt.datetime) -> bool:
        p = self.policy()
        return bool(p) and p.lab_barred(room, floor, family, at)

    def apply_limits(self) -> None:
        """Give the floor risk manager the [risk] limits tightened by the directives in force now."""
        fl = getattr(self.ctx, 'floor', None)
        if fl is None:
            return
        from ..models import RiskLimits
        s, p, now = self.settings, self.policy(), self.clock()
        dd = [x['params']['limit'] for x in p.in_force_at('max_drawdown', now) if x['scope_kind'] == 'fund']
        lim = RiskLimits(max_gross_leverage=p.leverage_limit(None, now, s.max_gross_leverage),
                         max_trial_drawdown=min([s.max_trial_drawdown] + dd),
                         max_floor_drawdown=min([s.max_floor_drawdown] + dd))
        if lim != fl.limits:
            fl.limits = lim
            fl.dirty = True

    # -- the meter

    def charge(self, kind: str, usd: float, what: str | None = None) -> None:
        """Record a real cost as it is spent (LLM tokens, compute). Other code calls this."""
        if kind not in METER_KINDS:
            raise ValueError(f'kind {kind!r}: expected one of {", ".join(METER_KINDS)}')
        if not (isinstance(usd, (int, float)) and math.isfinite(usd) and usd >= 0):
            raise ValueError('usd: expected a finite amount of 0 or more')
        self.store.charge(self.clock(), kind, usd, what)

    def spend_30d(self) -> float:
        if not self._opened():
            return 0.0
        since = self.clock() - dt.timedelta(days=30)
        return sum(c['usd'] for c in self.store.charges() if c['ts'] > since)

    def budget(self) -> float | None:
        """The monthly cap from cost_budget directives in force now (the lowest), or None."""
        xs = self.policy().in_force_at('cost_budget', self.clock())
        return min(x['params']['monthly_usd'] for x in xs) if xs else None

    def within_budget(self, extra: float = 0.0) -> bool:
        """False when metered spend over 30 days (plus `extra`) is over the cost_budget. Callers slow down."""
        cap = self.budget()
        return cap is None or self.spend_30d() + extra <= cap

    # -- the treasury

    def _book(self):
        return self.ctx.fund.book()

    def _fees(self, book) -> dict[dt.date, float] | None:
        """Exchange fees inside the fund's income: each seed trial's trade fees, in proportion to what the
        fund held of that strategy at the close before the trade."""
        src = self.ctx.source
        out: dict[dt.date, float] = {}
        for x in book.strategies():
            if x['source'] != 'seed' or not x.get('trial_id'):
                continue
            scale = book.exposure(x['id'])
            if not scale:
                continue
            for tr in src.trades(x['trial_id']):
                try:
                    d = dt.datetime.fromisoformat(str(tr.entry_time).replace('Z', '+00:00')).date()
                except ValueError:
                    continue
                if scale.get(d):
                    out[d] = out.get(d, 0.0) + float(tr.fee) * scale[d]
        return out

    def _since(self) -> dt.datetime | None:
        """When the owner last started the fund again (fresh_start.py): what was recorded before belongs to the
        fund it replaced."""
        form = getattr(self.ctx, 'form', None)
        return form.begun['ts'] if form is not None and form.begun else None

    def _since_day(self) -> dt.date | None:
        ts = self._since()
        return ts.astimezone(dt.timezone.utc).date() if ts else None

    def _flows(self) -> list[dict]:
        return self.store.flows(self._since()) if self._opened() else []

    def reserve_months(self) -> float:
        xs = self.policy().in_force_at('solvency', self.clock())
        return max(x['params']['reserve_months'] for x in xs) if xs else self.settings.ceo.default_reserve_months

    def calc(self) -> TR.TreasuryCalc:
        book = self._book()
        charges = self.store.charges() if self._opened() else []
        capital = sum(fl.capital for fl in book.floors.values())
        form = getattr(self.ctx, 'form', None)
        return TR.build(book.fund_equity(), capital=capital, costs=self.settings.costs, charges=charges,
                        schedule=[(d, s.costs) for d, s in form.steps] if form is not None else None,
                        reserve_months=self.reserve_months(), fees=self._fees(book), now=self.clock(),
                        flows=self._flows())

    def treasury(self) -> dict:
        with self._lock:
            return self.calc().api()

    # -- the runway

    def _forecast(self, t: TR.TreasuryCalc, book) -> dict:
        eq = [v for _, v in book.fund_equity()]
        returns = [eq[i] / eq[i - 1] - 1 for i in range(1, len(eq)) if eq[i - 1] > 0]
        tok = next((c['monthly'] for c in t.lines if c['kind'] == 'tokens'), 0.0)
        fixed = t.costs_monthly - tok - t.tax_monthly
        solvency = bool(self.policy().in_force_at('solvency', self.clock()))
        reserve = t.reserve_months * t.costs_monthly if solvency else 0.0
        return R.forecast(returns, nav=t.nav, fixed_monthly=fixed, variable_monthly=tok, settings=self.settings.ceo,
                          run_at=self.clock(), tax_rate=self.settings.costs.tax_provision_rate, cash_reserve=reserve)

    def maybe_forecast(self, t: TR.TreasuryCalc | None = None, force: bool = False) -> dict | None:
        """Run and store a forecast when none exists for today, the fund has a newer daily mark, or `force`."""
        with self._lock:
            book = self._book()
            t = t or self.calc()
            today = self.clock().astimezone(dt.timezone.utc).date().isoformat()
            last = self.store.runs(1, self._since())
            as_of = t.as_of.isoformat() if t.as_of else None
            if not force and last and last[0]['_day'] == today and (last[0]['_as_of'] or '') >= (as_of or ''):
                return None
            f = self._forecast(t, book)
            self.store.add_run(f['run_at'], t.as_of, f)
            log.info('runway forecast: median %s months, P(close 12m) %.2f, %d evidence days',
                     f['median_months'], f['p_close_12m'], f['evidence_days'])
            return f

    @staticmethod
    def _clean(doc: dict) -> dict:
        return {k: v for k, v in doc.items() if not k.startswith('_')}

    def latest_forecast(self) -> dict | None:
        runs = self.store.runs(1, self._since())
        return self._clean(runs[0]) if runs else None

    def runway(self) -> dict:
        with self._lock:
            self.maybe_forecast()
            runs = self.store.runs(RUNS_SHOWN + 1, self._since())
            if not runs:
                return dict(latest=None, history=[])
            return dict(latest=self._clean(runs[0]), history=[dict(self._clean(r), band=[]) for r in runs[1:]])

    # -- breaches, alerts, the headline

    def _drawdown_limit(self) -> float:
        p, now = self.policy(), self.clock()
        dd = [x['params']['limit'] for x in p.in_force_at('max_drawdown', now) if x['scope_kind'] == 'fund']
        return min([self.settings.max_floor_drawdown] + dd)

    def _benchmark(self, book):
        best = None
        for x in book.strategies():
            b = x.get('benchmark') or {}
            if list(x.get('symbols') or []) == ['BTCUSDT'] and b.get('equity'):
                if best is None or len(b['equity']) > len(best):
                    best = b['equity']
        return [(d if isinstance(d, dt.date) else dt.date.fromisoformat(str(d)), float(v)) for d, v in best or []]

    def _current_breaches(self, t: TR.TreasuryCalc, book) -> dict[tuple[int, str], str]:
        now, p = self.clock(), self.policy()
        out: dict[tuple[int, str], str] = {}
        for x in p.in_force_at('solvency', now):
            req = x['params']['reserve_months'] * t.costs_monthly
            if t.costs_monthly > 0 and t.nav < req:
                out[(x['id'], 'reserve')] = (f'Solvency: NAV {H._usd(t.nav)} is under the {x["params"]["reserve_months"]:g}'
                                             f'-month reserve of {H._usd(req)} (paper income, real costs).')
        for x in p.in_force_at('cost_budget', now):
            spent = self.spend_30d()
            if spent > x['params']['monthly_usd']:
                out[(x['id'], 'spend')] = (f'Cost budget: ${spent:,.2f} of tokens and compute in the last 30 days, over '
                                           f'the ${x["params"]["monthly_usd"]:,.2f} budget.')
        holdings = []
        for f in book.floors:
            for tid in book.trader_ids(f):
                tr = book.trader(tid)
                for h in tr['holdings']:
                    holdings.append((f, tid, book.strategy(h['strategy_id'])))
        # Held at the latest close but barred from the next one: dropped then, a breach until it is.
        nxt = now.astimezone(dt.timezone.utc).date()
        for f, tid, s in holdings:
            why = p.barred(s['family'], s['symbols'], f, tid, s['id'], nxt) if p else None
            if why:
                out[(int(why.split()[1]), f'{tid}:{s["id"]}')] = (f'{tid} still holds {s["name"]} ({why}); it is dropped '
                                                                  'at the next close.')
            for x in p.long_holds(f, s['id'], nxt) if p else []:
                eq = [v for _, v in s['equity']]
                if len(eq) < 2 or eq[-1] >= eq[0]:
                    continue
                logs = [math.log(eq[i] / eq[i - 1]) for i in range(1, len(eq))]
                post = R.posterior(logs, p.prior_days, p.prior_vol_annual, p.prior_edge_annual)
                left = max(1, x['params']['horizon_days'] - len(logs))
                pg = R.p_gain(post, math.log(eq[-1] / eq[0]), left)
                if pg < x['params']['min_p_gain']:
                    out[(x['id'], f'{tid}:{s["id"]}')] = (f'Long hold: {s["name"]} is in a loss with a {pg:.0%} chance '
                                                          f'of recovering in {left} days; it is cut at the next close.')
        nav = [v for _, v in t.nav_series]
        for x in p.in_force_at('max_drawdown', now):
            lim = x['params']['limit']
            if x['scope_kind'] == 'fund' and nav and max(nav) > 0:
                dd = 1 - nav[-1] / max(nav)
                if dd > lim:
                    out[(x['id'], 'fund')] = f'Drawdown: NAV is {dd:.1%} below its high-water mark, over the {lim:.0%} limit.'
            elif x['scope_kind'] == 'floor':
                eq = [v for _, v in book.floors[x['scope_id']].equity] if x['scope_id'] in book.floors else []
                if eq and max(eq) > 0 and 1 - eq[-1] / max(eq) > lim:
                    out[(x['id'], x['scope_id'])] = (f'Drawdown: the {D.FLOOR_NAMES[x["scope_id"]]} floor is '
                                                     f'{1 - eq[-1] / max(eq):.1%} below its peak, over {lim:.0%}.')
            elif x['scope_kind'] == 'strategy':
                s = book.strategy(x['scope_id'])
                eq = [v for _, v in (s or {}).get('equity') or []]
                if eq and max(eq) > 0 and 1 - eq[-1] / max(eq) > lim:
                    out[(x['id'], x['scope_id'])] = (f'Drawdown: {s["name"]} is {1 - eq[-1] / max(eq):.1%} below its '
                                                     f'peak, over {lim:.0%}.')
        lev = [x for x in p.in_force_at('max_gross_leverage', now)]
        if lev and getattr(self.ctx, 'floor', None) is not None:
            totals = self.ctx.floor.snapshot().totals
            for x in lev:
                if totals.leverage is not None and totals.leverage > x['params']['limit']:
                    out[(x['id'], 'floor')] = (f'Leverage: the trading floor is at {totals.leverage:.2f}x, over the '
                                               f'{x["params"]["limit"]:g}x limit.')
        return out

    def _event(self, kind: str, message: str, ts: dt.datetime) -> None:
        from ..models import Event
        hub, src = self.ctx.hub, self.ctx.source
        e = Event(seq=hub.next_seq(), ts=ts, kind=kind, trial_id=None, message=message)
        try:
            if hasattr(src, 'transaction'):
                with src.transaction():
                    src.add_event(e)
            else:
                src.add_event(e)
        except Exception:  # noqa: BLE001 - an event that can't be stored is still broadcast and logged
            log.exception('could not store a CEO event')
        hub.publish('event', e, seq=e.seq)

    def check(self) -> tuple[TR.TreasuryCalc, list[dict]]:
        """Directive breaches, today's snapshot and the alerts, as of now. Returns the treasury and indicators."""
        with self._lock:
            now = self.clock()
            self.apply_limits()
            book = self._book()
            t = self.calc()
            self.maybe_forecast(t)
            raised, cleared = D.update_breaches(self.store, self._current_breaches(t, book), now)
            for b in raised:
                self._event('directive_breach', f'Directive {b["directive_id"]} breached: {b["message"]}', now)
            for b in cleared:
                self._event('directive_cleared', f'Directive {b["directive_id"]} is met again: {b["message"]}', now)
            today = now.astimezone(dt.timezone.utc).date()
            xs = H.indicators(t, self.latest_forecast(), self._benchmark(book), self._drawdown_limit(),
                              D.listing(self.store, now), D.open_breaches(self.store), self.settings.ceo,
                              self.store.previous_snapshot(today, self._since_day()), self.settings.fund.min_days,
                              self.settings.fund.judge_days)
            self.store.set_snapshot(today, H.snapshot(xs))
            raised, cleared = H.update_alerts(self.store, xs, now)
            for a in raised:
                self._event('alert_raised', f'{a["level"].capitalize()}: {a["message"]}', now)
            for a in cleared:
                self._event('alert_cleared', f'Cleared: {a["message"]}', now)
            return t, xs

    def headline(self) -> dict:
        t, xs = self.check()
        open_ = H.alerts(self.store, open_only=True, limit=100)
        open_.sort(key=lambda a: (a['level'] != 'critical', -a['id']))
        return dict(as_of=t.as_of, indicators=xs, alerts=open_, paper_note=PAPER_NOTE)

    def alerts(self, open_only: bool = False, limit: int = 100) -> list[dict]:
        with self._lock:
            if not self._opened():
                return []
            return H.alerts(self.store, open_only=open_only, limit=limit)

    # -- directives

    def directives(self) -> dict:
        with self._lock:
            if not self._opened():
                return dict(directives=[], breaches=[])
            return dict(directives=D.listing(self.store, self.clock()), breaches=D.breaches(self.store))

    # -- the owner's money

    def add_flow(self, usd: float, note: str) -> dict:
        """Record money the owner puts in (+) or takes out (-). It counts from today (UTC), as fund cash."""
        if abs(usd) < 0.01:
            raise ValueError('usd: give an amount to put in (positive) or take out (negative)')
        with self._lock:
            now = self.clock()
            if usd < 0:
                nav = self.calc().nav
                if nav + usd < 0:
                    raise ValueError(f'usd: the fund has {H._usd(nav)}, so {H._usd(-usd)} cannot be taken out')
            f = self.store.add_flow(now, usd, note.strip())
            what = f'put {H._usd(usd)} into' if usd > 0 else f'took {H._usd(-usd)} out of'
            self._event('owner_capital', f'The owner {what} the fund' + (f': {f["note"]}.' if f['note'] else '.'), now)
            self.maybe_forecast(force=True)
            return f

    def fund_start(self) -> dict:
        with self._lock:
            return FS.state(self)

    def start_again(self, directional: float, market_neutral: float, start: dt.date | None) -> dict:
        with self._lock:
            return FS.start_again(self, directional, market_neutral, start)

    def _money(self, t: TR.TreasuryCalc) -> O.Money:
        book, doc = self._book(), t.api()
        desk = getattr(self.ctx, 'desk', None)
        return O.Money(start=book.start, floors={B.FLOOR_NAMES[f]: fl.capital for f, fl in book.floors.items()},
                       nav=t.nav, as_of=t.as_of, costs_monthly=t.costs_monthly,
                       salary_monthly=self.settings.costs.salary_monthly, reserve_months=t.reserve_months,
                       income_monthly=doc['income_30d'], owner_in=t.owner_in, owner_out=t.owner_out,
                       forecast=self.latest_forecast(), p_safe=self.settings.ceo.p_close_12m_warn,
                       desk=desk.states() if desk is not None else None, reset_at=self._since())

    def owner(self) -> dict:
        with self._lock:
            now = self.clock()
            t = self.calc()
            self.maybe_forecast(t)
            flows = sorted(self._flows(), key=lambda f: (f['ts'], f['id']), reverse=True)
            return dict(as_of=t.as_of, at=now, answers=O.answers(self._money(t), now), flows=flows)

    def _net(self) -> float | None:
        """Longs minus shorts across the fund now, USD; None when any floor holds something not known."""
        net = 0.0
        for fid in B.FLOORS:
            r = self.ctx.fund.floor_risk(fid)
            if r is None:
                continue
            if r.get('stance') == 'unknown' or float(r.get('unknown') or 0) >= 0.5:
                return None
            net += float(r.get('net') or 0)
        return net

    def overnight(self) -> dict:
        """Can the CEO go to sleep (overnight.py)?"""
        live = getattr(self.ctx, 'live', None)
        msg = live.message() if live is not None else None
        events = [dict(ts=e.ts, kind=e.kind, message=e.message) for e in self.ctx.source.events()]
        with self._lock:
            now = self.clock()
            t = self.calc()
            self.maybe_forecast(t)
            m = self._money(t)
            alerts = H.alerts(self.store, open_only=True, limit=100) if self._opened() else []
            n = NT.Night(now=now, host=self.settings.host, feed=msg.feed if msg else 'down',
                         prices_live=bool(msg and msg.live),
                         feed_kind=msg.feed_kind if msg else 'none', desk=m.desk, nav_series=t.nav_series,
                         btc=self._benchmark(self._book()), limit=self._drawdown_limit(),
                         warn=self.settings.ceo.drawdown_warn, critical=self.settings.ceo.drawdown_critical,
                         net=self._net(), top_up=O._top_up(m), alerts=alerts, events=events)
            return NT.overnight(n)

    def issue(self, body: Any) -> dict:
        with self._lock:
            d = D.issue(self.store, body, self.clock())
            self.apply_limits()
            return d

    def revoke(self, did: int) -> dict | None:
        with self._lock:
            d = D.revoke(self.store, did, self.clock())
            if d is not None:
                self.apply_limits()
            return d

    def glossary(self) -> list[dict]:
        return G.entries()

    # -- the background task

    async def run(self, ctx: Any = None) -> None:
        """At startup and every [ceo] check_seconds: forecast after a new daily mark, then breaches and alerts."""
        while True:
            try:
                await asyncio.to_thread(self.check)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - keep the server running; the error is logged
                log.exception('CEO check failed')
            await asyncio.sleep(self.settings.ceo.check_seconds)


async def run_ceo(ctx: Any) -> None:
    """Background task for create_app: the nightly forecast, directive breaches and alerts."""
    await ctx.ceo.run(ctx)
