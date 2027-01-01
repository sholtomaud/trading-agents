"""The owner's questions about the fund's money, answered in a line each (GET /api/owner).

The fund is run as production will run it: costs, the owner's salary and any money the owner puts in or takes
out are paid by the fund in the simulation exactly as they would be for real. So no answer here ever says "it
is only paper"; each one comes from the fund's own money and costs.

Pure: `answers` takes plain numbers and the latest runway forecast and returns OwnerAnswer dicts.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

MONTH_DAYS = 30.4375
MINUS = '\u2212'


def _usd(x: float) -> str:
    s = f'${abs(x):,.0f}'
    return (MINUS + s) if round(x) < 0 else s


def _date(d: dt.date) -> str:
    return f'{d:%b} {d.day}, {d.year}'


def _months(x: float) -> str:
    return 'less than a month' if x < 1 else f'about {x:.0f} month{"s" if round(x) != 1 else ""}'


def _add_months(d: dt.date, m: float) -> dt.date:
    return d + dt.timedelta(days=round(m * MONTH_DAYS))


@dataclass
class Money:
    """What the answers need, all from the treasury, the runway forecast, the settings and the desk."""
    start: dt.date | None                   # first marked day
    floors: dict[str, float]                # starting capital by floor name
    nav: float                              # the fund now, after costs and owner money, at the latest mark
    as_of: dt.date | None                   # that mark
    costs_monthly: float                    # every cost a month, salary included
    salary_monthly: float
    reserve_months: float                   # the cash the fund keeps for costs, in months of costs
    income_monthly: float                   # trading income over the last 30 days
    owner_in: float = 0.0                   # money the owner put in since the start
    owner_out: float = 0.0                  # ... and took out
    forecast: dict | None = None            # the latest runway forecast (runway.py), with its band
    p_safe: float = 0.2                     # the chance of closing within 12 months the owner accepts ([ceo] warn)
    desk: list[dict] | None = None          # the desk's strategies (live/desk.py state), None when the desk is off
    settings_link: str = '/ceo/settings?form=costs'
    trading_days: int = 0
    notes: list[str] = field(default_factory=list)
    reset_at: dt.datetime | None = None     # when the owner last started the fund again in the app


def _answer(key, question, answer, why, status, link=None, link_text=None) -> dict:
    return dict(key=key, question=question, answer=answer, why=why, status=status, link=link, link_text=link_text)


def _start(m: Money) -> dict:
    total = sum(m.floors.values())
    split = ' and '.join(f'{_usd(v)} for {k}' for k, v in m.floors.items())
    when = f' on {_date(m.start)}' if m.start else ''
    extra = ''
    if m.owner_in >= 0.5 or m.owner_out >= 0.5:
        extra = (f' Since then you put in {_usd(m.owner_in)} and took out {_usd(m.owner_out)}.')
    if m.reset_at:
        where = (f'You started the fund again on {_date(m.reset_at.date())}, and every figure counts from there. The '
                 'funds before it are listed in Settings.')
    else:
        where = ('It is set in the server\'s settings file ([fund] directional_capital and market_neutral_capital); '
                 'changing it there rewrites their history. Starting again in Settings keeps it.')
    return _answer('start', 'What did the fund start with?', f'{_usd(total)}{when}',
                   f'{split}. {where} Money you add later is recorded below, from its date.' + extra, 'info',
                   '/ceo/settings?form=start', 'Start again')


def _worth(m: Money) -> dict:
    start = sum(m.floors.values()) + m.owner_in - m.owner_out
    diff = m.nav - start
    when = f' at the close of {_date(m.as_of)}' if m.as_of else ''
    word = 'up' if diff >= 0.5 else 'down' if diff <= -0.5 else 'level'
    tail = f', {word} {_usd(abs(diff))}' if word != 'level' else ', level with what went in'
    return _answer('worth', 'What is it worth now?', f'{_usd(m.nav)}{tail}',
                   f'After every cost{" and your salary" if m.salary_monthly > 0 else ""}{when}. Trading changed it '
                   f'by {_usd(m.income_monthly)} over the last 30 days. The live strip below moves it with prices '
                   'between marks.', 'info', '/ceo/treasury', 'Treasury')


def _reserve(m: Money) -> float:
    return m.reserve_months * m.costs_monthly


YEAR_MONTHS = 12


def _top_up(m: Money) -> tuple[float, dt.date | None]:
    """How much to add, and by when, for the fund to stay above its reserve for the next 12 months on 9 simulated
    paths in 10: the deepest shortfall of the worst tenth over that year, due when the first shortfall comes."""
    need = _reserve(m)
    band = [p for p in (m.forecast or {}).get('band') or [] if p['month'] <= YEAR_MONTHS]
    short = [(need - p['p10'], p['month']) for p in band if p['p10'] < need]
    now = need - m.nav if m.nav < need else 0.0
    deepest = max([now] + [x for x, _ in short])
    if deepest < 0.5 or m.as_of is None:
        return 0.0, None
    first = 0 if now > 0 else min(mo for _, mo in short)
    return deepest, (m.as_of if first == 0 else _add_months(m.as_of, first))


def _add(m: Money) -> dict:
    q = 'Do you need to put more money in?'
    if m.costs_monthly <= 0:
        return _answer('add', q, 'No: nothing is costing the fund money',
                       'No costs are entered, so only trading moves the fund. Enter the monthly costs, your salary '
                       'among them, and this answer says how much to add and by when.', 'unknown',
                       m.settings_link, 'Enter costs')
    reserve = _reserve(m)
    amount, by = _top_up(m)
    if amount >= 0.5:
        when = 'now' if by == m.as_of else f'by {_date(by)}'
        return _answer('add', q, f'Yes: about {_usd(amount)} {when}',
                       f'The fund keeps {m.reserve_months:g} months of costs ({_usd(reserve)}) in reserve. '
                       + (f'It has {_usd(m.nav)}, below that.' if when == 'now' else
                          f'On the worst tenth of the simulated paths it falls below that {when}, at today\'s costs of '
                          f'{_usd(m.costs_monthly)} a month and the trading results so far. That amount keeps it above '
                          'the reserve for the next 12 months on 9 paths in 10.'), 'warn',
                       '/ceo/runway', 'Runway')
    return _answer('add', q, 'No',
                   f'On 9 simulated paths in 10 the fund stays above its {m.reserve_months:g}-month reserve '
                   f'({_usd(reserve)}) for the next 12 months, paying {_usd(m.costs_monthly)} a month in costs.', 'ok',
                   '/ceo/runway', 'Runway')


def _salary(m: Money) -> dict:
    q = 'Can the fund pay your salary?'
    other = max(m.costs_monthly - m.salary_monthly, 0.0)
    # From capital alone, with no trading income: the most it can pay each month for 12 months and still hold the
    # reserve (of all costs, salary included) at the end.
    most = max(m.nav / (12 + m.reserve_months) - other, 0.0)
    earn = f'To pay it for good, trading has to earn the costs: {_usd(other + max(m.salary_monthly, most))} a month'
    so_far = f'; it earned {_usd(m.income_monthly)} over the last 30 days.'
    if m.salary_monthly <= 0:
        return _answer('salary', q, f'Up to about {_usd(most)} a month' if most >= 0.5 else 'Not from capital',
                       'No salary is set. ' + (f'From capital alone the fund could pay up to {_usd(most)} a month for '
                       f'12 months and still keep its {m.reserve_months:g}-month reserve. ' if most >= 0.5 else
                       'Its capital is already needed for the reserve and the other costs. ') + earn + so_far
                       + ' Set your salary in Settings and the fund pays it every day like any cost.', 'info',
                       m.settings_link, 'Set your salary')
    amount, by = _top_up(m)
    left = m.nav - _reserve(m)
    cover = left / m.costs_monthly if m.costs_monthly > 0 else 0.0
    if amount < 0.5:
        return _answer('salary', q, f'Yes: {_usd(m.salary_monthly)} a month',
                       f'The fund pays it daily with the other costs ({_usd(m.costs_monthly)} a month in all) and '
                       f'stays above its reserve on 9 simulated paths in 10. From capital alone it covers '
                       f'{_months(max(cover, 0.0))} of all costs beyond the reserve. ' + earn + so_far, 'ok',
                       m.settings_link, 'Change it')
    when = 'now' if by == m.as_of else f'by {_date(by)}'
    return _answer('salary', q, f'Only if you add about {_usd(amount)} {when}',
                   f'At {_usd(m.salary_monthly)} a month with {_usd(other)} of other costs, the fund falls below its '
                   f'reserve {when} on the worst tenth of simulated paths. It could pay about {_usd(most)} a month '
                   'from capital for 12 months instead. ' + earn + so_far, 'warn', m.settings_link, 'Change it')


def _ago(t: dt.datetime, now: dt.datetime) -> str:
    s = (now - t).total_seconds()
    if s < 90:
        return 'just now'
    if s < 5400:
        return f'{s / 60:.0f} minutes ago'
    if s < 172800:
        return f'{s / 3600:.0f} hours ago'
    return f'{s / 86400:.0f} days ago'


def _until(t: dt.datetime, now: dt.datetime) -> str:
    s = (t - now).total_seconds()
    if s <= 90:
        return 'any moment'
    if s < 5400:
        return f'in {s / 60:.0f} minutes'
    return f'in {s / 3600:.0f} hours' if s < 172800 else f'in {s / 86400:.0f} days'


def _trading(m: Money, now: dt.datetime) -> dict:
    q = 'Is it trading right now?'
    if m.desk is None:
        return _answer('trading', q, 'Unknown: the live desk is off',
                       'Without the desk ([desk] in the settings file) strategies are replayed once a day from the '
                       'archive, so this page cannot say what they are doing now.', 'unknown')
    xs = m.desk
    if not xs:
        return _answer('trading', q, 'No: no strategy is on the desk yet',
                       'Strategies join the desk once they are in a floor\'s pool.', 'warn', '/strategies', 'Strategies')
    holding = [x for x in xs if x['status'] == 'holding']
    waiting = [x for x in xs if x['status'] == 'waiting']
    late = [x for x in xs if x.get('late')]
    decided = [x['last_decision_at'] for x in xs if x.get('last_decision_at')]
    upcoming = sorted((x for x in xs if x.get('next_decision_at')), key=lambda x: x['next_decision_at'])
    parts = [f'{len(holding)} of {len(xs)} strategies hold a position'
             + (f' ({", ".join(x["name"] for x in holding[:3])})' if holding else '')]
    flat = len(xs) - len(holding) - len(waiting)
    if flat:
        parts.append(f'{flat} chose to hold nothing at their last decision')
    if waiting:
        parts.append(f'{len(waiting)} cannot decide yet ({waiting[0]["reason"]})')
    why = '; '.join(parts) + '.'
    if decided:
        why += f' Last decision {_ago(max(decided), now)}.'
    if upcoming:
        n = upcoming[0]
        why += f' Next: {n["name"]} {_until(n["next_decision_at"], now)}.'
    if late:
        why += f' {len(late)} {"is" if len(late) == 1 else "are"} overdue: their prices have not arrived.'
    trades = sum(int(x.get('trade_count') or 0) for x in xs)
    if late or (waiting and not holding):
        status, head = 'warn', 'Partly: some strategies are stuck'
    elif holding:
        status, head = 'ok', f'Yes: {len(holding)} position{"s" if len(holding) != 1 else ""} open'
    else:
        status, head = 'ok', 'Watching: every strategy is in cash by choice'
    return _answer('trading', q, head, why + f' {trades} trades recorded so far.', status, '/strategies', 'Strategies')


def answers(m: Money, now: dt.datetime) -> list[dict]:
    return [_start(m), _worth(m), _add(m), _salary(m), _trading(m, now)]
