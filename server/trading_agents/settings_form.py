"""The settings the owner changes in the app instead of the .ini: GET /api/settings, POST /api/settings/{group}.

The .ini (or its defaults) is the starting point. What a form saves is one more row in the CEO's SQLite file
(ceo/store.py, `settings`) and is laid over it, at once and at every later start. Rows are never edited.

Costs and risk limits are dated: they count from the UTC day they were saved, and every earlier day keeps the
values it had (`SettingsForm.steps`). So a change here never rewrites a past result, the rule directives follow.

Not offered: machine settings (host, port, folders, data source), credentials, and anything that would replay
the fund's history (trader rules, the lab's windows and gates). Those stay in the .ini. Starting capital is not a
form here either: the owner starts the fund again with it (ceo/fresh_start.py), and it is laid over the .ini first.
"""
from __future__ import annotations

import configparser
import dataclasses
import datetime as dt
import json
import logging
import math
import os
import re
from dataclasses import dataclass
from typing import Any

from . import config as C

log = logging.getLogger(__name__)

NUMERIC = ('money', 'number', 'integer', 'percent')
_TIME = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    help: str
    kind: str                       # money, number, integer, percent (shown as 0 to 100), boolean, choice, text, time
    suggested: Any = None           # None: the server's default
    min: float | None = None
    max: float | None = None
    step: float | None = None
    unit: str | None = None
    options: tuple[str, ...] = ()
    restart: bool = False


@dataclass(frozen=True)
class Group:
    key: str
    title: str
    help: str
    applies: str
    fields: tuple[Field, ...]
    ordered: tuple[tuple[str, str], ...] = ()   # (a, b): a may not be above b


DATED = 'Counts from the day you save it. Earlier days keep the values they had.'
NOW = 'Applies as soon as you save it.'


def _monthly(key: str, label: str, help_: str, suggested: float = 0.0) -> Field:
    return Field(key, label, help_, 'money', suggested, min=0, max=1e9, step=1, unit='USD a month')


GROUPS = (
    Group('costs', 'Costs', 'What the fund spends in real money. The runway and net cash flow need at least one amount.',
          DATED, (
              _monthly('hosting_monthly', 'Hosting', 'A small always-on virtual machine is about $25. Enter 0 if the '
                       'app only runs on your own computer.', 25.0),
              _monthly('tokens_monthly_budget', 'AI tokens', 'Your monthly budget for the assistant. It is used as the '
                       'estimate until real use is metered.', 20.0),
              _monthly('salary_monthly', 'Your salary', 'What you draw from the fund. 0 until you do.'),
              _monthly('compute_monthly', 'Extra computing', 'Rented computing beyond hosting, as an estimate.'),
              _monthly('other_monthly', 'Other fixed costs', 'Anything else fixed: data, accounting, subscriptions.'),
              Field('tax_provision_rate', 'Tax set aside', 'Share of this year\'s positive income to set aside. This is '
                    'not tax advice: ask an accountant for the rate.', 'percent', 0.0, min=0, max=99, step=1, unit='%'),
          )),
    Group('risk', 'Risk limits', 'The most the traders may risk. A directive can tighten these for a while; only this '
          'form can loosen them.', DATED, (
              Field('max_gross_leverage', 'Maximum leverage', 'Total positions, long plus short, as a multiple of equity.',
                    'number', min=0.1, max=100, step=0.1, unit='x equity'),
              Field('max_trial_drawdown', 'Strategy drawdown limit', 'A strategy that falls this far from its peak goes '
                    'on probation.', 'percent', min=0.1, max=99, step=1, unit='%'),
              Field('max_floor_drawdown', 'Floor drawdown limit', 'Traders cut or hedge as a floor nears this fall from '
                    'its peak.', 'percent', min=0.1, max=99, step=1, unit='%'),
          )),
    Group('alerts', 'Runway and alerts', 'When the CEO page warns you, and how much cash the fund should hold back.', NOW, (
        Field('default_reserve_months', 'Cash reserve', 'Months of costs to keep in hand. A solvency directive overrides '
              'it.', 'number', min=0, max=60, step=0.5, unit='months of costs'),
        Field('close_reserve_months', 'Close the fund at', 'The forecast counts the fund as closed when it cannot cover '
              'this many months of costs.', 'number', min=0, max=60, step=0.5, unit='months of costs'),
        Field('runway_warn_months', 'Runway warning', 'Warn when the expected runway is shorter than this.', 'number',
              min=0, max=120, step=1, unit='months'),
        Field('runway_critical_months', 'Runway critical', 'Critical when it is shorter than this.', 'number', min=0,
              max=120, step=1, unit='months'),
        Field('p_close_12m_warn', 'Closing chance warning', 'Warn when the chance of closing within a year passes this.',
              'percent', min=1, max=99, step=1, unit='%'),
        Field('p_close_12m_critical', 'Closing chance critical', 'Critical when that chance passes this.', 'percent',
              min=1, max=99, step=1, unit='%'),
        Field('drawdown_warn', 'Drawdown warning', 'Warn when this share of the floor drawdown limit is used.', 'percent',
              min=1, max=100, step=1, unit='% of the limit'),
        Field('drawdown_critical', 'Drawdown critical', 'Critical when this share of the limit is used.', 'percent',
              min=1, max=100, step=1, unit='% of the limit'),
        Field('negative_cash_flow_months', 'Negative cash flow', 'Critical after this many months in a row of spending '
              'more than the fund earns.', 'integer', min=1, max=60, step=1, unit='months in a row'),
        Field('benchmark_days', 'Benchmark window', 'Compare the fund with holding Bitcoin over this many days.',
              'integer', min=2, max=3650, step=1, unit='days'),
    ), (('runway_critical_months', 'runway_warn_months'), ('p_close_12m_warn', 'p_close_12m_critical'),
        ('drawdown_warn', 'drawdown_critical'))),
    Group('assistant', 'Assistant', 'The Ask panel. It also needs a Claude credential on the server, which is never '
          'entered here: run "ant auth login" or set ANTHROPIC_API_KEY.', NOW, (
              Field('enabled', 'Assistant on', 'Each question costs real money, charged to the treasury.', 'boolean'),
              Field('model', 'Model', 'The Claude model id. If you change it, check the prices below.', 'text'),
              Field('effort', 'Thinking effort', 'Higher answers better, slower and at more cost.', 'choice',
                    options=C.EFFORTS),
              Field('max_iterations', 'Steps per question', 'How many times it may look something up before answering.',
                    'integer', min=1, max=50, step=1, unit='model calls'),
              Field('max_tokens', 'Longest reply', 'The cap on one model call.', 'integer', min=1, max=128000, step=1,
                    unit='tokens'),
              Field('price_input_per_mtok', 'Input price', 'Used to meter the cost of each question.', 'money', min=0,
                    max=10000, step=0.01, unit='USD per million tokens'),
              Field('price_output_per_mtok', 'Output price', 'Used to meter the cost of each question.', 'money', min=0,
                    max=10000, step=0.01, unit='USD per million tokens'),
              Field('price_cache_read_per_mtok', 'Cache read price', 'Used to meter the cost of each question.', 'money',
                    min=0, max=10000, step=0.01, unit='USD per million tokens'),
              Field('price_cache_write_per_mtok', 'Cache write price', 'Used to meter the cost of each question.',
                    'money', min=0, max=10000, step=0.01, unit='USD per million tokens'),
          )),
    Group('lab', 'Lab', 'The trainee agents that search for new strategies, and how much of this computer they may use.',
          'Turning the lab on or off takes effect when the app restarts (make up). The rest applies at once.', (
              Field('enabled', 'Lab on', 'Trains new strategies on real market data. It downloads data and keeps the '
                    'processor busy.', 'boolean', restart=True),
              Field('max_workers', 'Processor cores', 'The most it may use. 0 means all but one.', 'integer', min=0,
                    max=256, step=1, unit='cores'),
              Field('pause_on_battery', 'Pause on battery', 'Stop training while a laptop is unplugged.', 'boolean'),
              Field('quiet_from', 'Quiet hours from', 'Local time. Leave both empty for none.', 'time', ''),
              Field('quiet_until', 'Quiet hours until', 'May be the next morning.', 'time', ''),
              Field('quiet_max_workers', 'Cores in quiet hours', '0 stops training during quiet hours.', 'integer', min=0,
                    max=256, step=1, unit='cores'),
          )),
)
BY_KEY = {g.key: g for g in GROUPS}
# Settings attribute, the config section and its parser, for the groups that are one section's dataclass.
_SECTIONS = {'costs': ('costs', 'costs', C.read_costs), 'alerts': ('ceo', 'ceo', C.read_ceo),
             'assistant': ('assistant', 'assistant', C.read_assistant)}


def values(s: C.Settings, group: str) -> dict[str, Any]:
    """The group's values as the form shows them."""
    if group == 'risk':
        raw = {f.key: getattr(s, f.key) for f in BY_KEY[group].fields}
    elif group == 'lab':
        q = s.compute.quiet_hours
        raw = dict(enabled=s.lab.enabled and s.compute.enabled, max_workers=s.compute.max_workers,
                   pause_on_battery=s.compute.pause_on_battery, quiet_from=f'{q[0]:%H:%M}' if q else '',
                   quiet_until=f'{q[1]:%H:%M}' if q else '', quiet_max_workers=s.compute.quiet_max_workers)
    else:
        section = getattr(s, _SECTIONS[group][0])
        raw = {f.key: getattr(section, f.key) for f in BY_KEY[group].fields}
    return {f.key: round(raw[f.key] * 100, 6) if f.kind == 'percent' else raw[f.key] for f in BY_KEY[group].fields}


def _suggested(f: Field, group: str) -> Any:
    return values(C.Settings(), group)[f.key] if f.suggested is None else f.suggested


def _check(f: Field, v: Any) -> Any:
    if f.kind == 'boolean':
        if not isinstance(v, bool):
            raise ValueError(f'{f.label}: expected on or off')
        return v
    if f.kind in NUMERIC:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f'{f.label}: enter a number')
        if (f.min is not None and v < f.min) or (f.max is not None and v > f.max):
            raise ValueError(f'{f.label}: enter a number from {f.min:g} to {f.max:,.0f}')
        if f.kind == 'integer':
            if v != int(v):
                raise ValueError(f'{f.label}: enter a whole number')
            return int(v)
        return float(v)
    if not isinstance(v, str):
        raise ValueError(f'{f.label}: expected text')
    v = v.strip()
    if f.kind == 'choice' and v not in f.options:
        raise ValueError(f'{f.label}: choose one of {", ".join(f.options)}')
    if f.kind == 'time' and v and not _TIME.match(v):
        raise ValueError(f'{f.label}: enter a time as HH:MM')
    return v


def clean(s: C.Settings, group: str, changes: dict[str, Any]) -> dict[str, Any]:
    """The group's full values with `changes` checked and laid over the current ones. ValueError says why not."""
    g = BY_KEY[group]
    unknown = set(changes) - {f.key for f in g.fields}
    if unknown:
        raise ValueError(f'{g.title} has no setting named {", ".join(sorted(unknown))}')
    if not changes:
        raise ValueError('Nothing to save')
    out = values(s, group)
    out.update({f.key: _check(f, changes[f.key]) for f in g.fields if f.key in changes})
    labels = {f.key: f.label for f in g.fields}
    for lo, hi in g.ordered:
        if out[lo] > out[hi]:
            raise ValueError(f'{labels[lo]} ({out[lo]:g}) may not be above {labels[hi]} ({out[hi]:g})')
    if group == 'lab' and bool(out['quiet_from']) != bool(out['quiet_until']):
        raise ValueError('Quiet hours: enter both times, or leave both empty')
    return out


def apply(s: C.Settings, group: str, changes: dict[str, Any]) -> C.Settings:
    """`s` with the changes made, checked by the same rules as the .ini."""
    form = clean(s, group, changes)
    raw = {f.key: form[f.key] / 100 if f.kind == 'percent' else form[f.key] for f in BY_KEY[group].fields}
    if group == 'risk':
        return dataclasses.replace(s, **raw)
    if group == 'lab':
        quiet = f'{raw["quiet_from"]}-{raw["quiet_until"]}' if raw['quiet_from'] else ''
        compute = dataclasses.replace(s.compute, enabled=raw['enabled'], max_workers=raw['max_workers'],
                                      pause_on_battery=raw['pause_on_battery'], quiet_hours=C.parse_quiet_hours(quiet),
                                      quiet_max_workers=raw['quiet_max_workers'])
        return dataclasses.replace(s, compute=compute, lab=dataclasses.replace(s.lab, enabled=raw['enabled']))
    attr, section, read = _SECTIONS[group]
    cp = configparser.ConfigParser(interpolation=None)
    now = dataclasses.asdict(getattr(s, attr))
    cp.read_dict({section: {k: str(v) for k, v in {**now, **raw}.items()}})
    try:
        return dataclasses.replace(s, **{attr: read(cp)})
    except ValueError as e:
        text = re.sub(r'^\[\w+\] ', '', str(e))
        for f in BY_KEY[group].fields:
            text = re.sub(rf'\b{f.key}\b', f.label, text)
        raise ValueError(text) from None


def _show(f: Field, v: Any) -> str:
    if f.kind == 'boolean':
        return 'on' if v else 'off'
    if f.kind == 'money':
        return f'${v:,.2f}'.removesuffix('.00')
    if f.kind in NUMERIC:
        return f'{v:g}{"%" if f.kind == "percent" else ""}'
    return v or 'none'


def _replay(base: C.Settings, rows: list[dict]) -> list[tuple[dt.date, C.Settings]]:
    """The settings from each UTC day on, starting with the .ini's; one step per day, its last save."""
    steps = [(dt.date.min, base)]
    for r in rows:
        try:
            s = apply(steps[-1][1], r['group'], r['values'])
        except (KeyError, ValueError) as e:
            log.warning('saved settings %s skipped: %s', r['id'], e)
            continue
        day = r['saved_at'].astimezone(dt.timezone.utc).date()
        if steps[-1][0] == day:
            steps[-1] = (day, s)
        else:
            steps.append((day, s))
    return steps


def _with_capital(s: C.Settings, begun: dict | None) -> C.Settings:
    if begun is None:
        return s
    return dataclasses.replace(s, fund=dataclasses.replace(s.fund, directional_capital=begun['directional'],
                                                           market_neutral_capital=begun['market_neutral']))


def overlay(settings: C.Settings) -> C.Settings:
    """The settings with everything saved in the app laid over them, for what is built before the app is."""
    if not os.path.exists(settings.ceo_db):
        return settings
    from .ceo.store import CeoStore
    store = CeoStore(settings.ceo_db)
    try:
        begun = (store.starts() or [None])[-1]
        return _replay(_with_capital(settings, begun), store.settings_rows())[-1][1]
    finally:
        store.close()


class SettingsForm:
    """`ctx.form`: reads and saves the forms, and keeps ctx.settings at what was saved last."""

    def __init__(self, ctx: Any):
        self.ctx, self.base = ctx, ctx.settings
        self.steps: list[tuple[dt.date, C.Settings]] = [(dt.date.min, self.base)]
        self.saved: dict[str, dt.datetime] = {}
        self.begun: dict | None = None      # the owner's latest fresh start (ceo/store.py, fund_starts)
        if os.path.exists(self.base.ceo_db):
            self.reload()

    def reload(self) -> None:
        rows = self.ctx.ceo.store.settings_rows()
        begun = (self.ctx.ceo.store.starts() or [None])[-1]
        self.steps = _replay(_with_capital(self.base, begun), rows)
        self.saved = {r['group']: r['saved_at'] for r in rows}
        self.ctx.settings, self.begun = self.steps[-1][1], begun

    @property
    def changed(self) -> bool:
        return bool(self.saved)

    def _needs_restart(self) -> bool:
        return values(self.ctx.settings, 'lab')['enabled'] != (self.ctx.lab is not None and self.ctx.pool is not None)

    def group(self, key: str) -> dict:
        g, now = BY_KEY[key], values(self.ctx.settings, key)
        return dict(key=g.key, title=g.title, help=g.help, applies=g.applies, saved_at=self.saved.get(key),
                    needs_restart=key == 'lab' and key in self.saved and self._needs_restart(),
                    fields=[dict(key=f.key, label=f.label, help=f.help, kind=f.kind, value=now[f.key],
                                 suggested=_suggested(f, key), min=f.min, max=f.max, step=f.step, unit=f.unit,
                                 options=list(f.options), restart=f.restart) for f in g.fields])

    def state(self) -> dict:
        return dict(groups=[self.group(g.key) for g in GROUPS])

    def save(self, key: str, changes: dict[str, Any]) -> dict | None:
        """Save one form. None for an unknown group; ValueError says what is wrong, and nothing is saved."""
        if key not in BY_KEY:
            return None
        ceo = self.ctx.ceo
        with ceo.lock:
            before = values(self.ctx.settings, key)
            apply(self.ctx.settings, key, changes)
            after = clean(self.ctx.settings, key, changes)
            ceo.store.save_settings(ceo.clock(), key, after)
            self.reload()
            if self.ctx.pool is not None:
                self.ctx.pool.settings = self.ctx.settings.compute
            diff = [f'{f.label} {_show(f, before[f.key])} to {_show(f, after[f.key])}' for f in BY_KEY[key].fields
                    if before[f.key] != after[f.key]]
            ceo.settings_changed(f'{BY_KEY[key].title} changed: {", ".join(diff)}.' if diff else None,
                                 forecast=key in ('costs', 'alerts'))
            return self.group(key)
