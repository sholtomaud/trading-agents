"""The Bayesian runway forecast (docs/ceo-plan.md, work package 18). Pure functions: no I/O, no clock.

Returns
    The fund's daily net trading return r (forward paper, after the strategies' full fees and
    funding) is modelled as Normal(mu, sigma^2) with a conjugate Normal-Inverse-Gamma prior that is
    sceptical: sigma^2 is Inverse-Gamma(a0 = prior_days / 2, b0 = a0 * s0^2) with
    s0 = prior_vol_annual / sqrt(365), so the prior's expected variance is near s0^2; mu | sigma^2 is
    Normal(0, sigma^2 / kappa0), centred on zero edge, with kappa0 = (s0 / (prior_edge_annual / 365))^2
    pseudo-days, so one standard deviation of the edge it allows is about prior_edge_annual a year
    (with prior_edge_annual = 0, kappa0 = prior_days). Each forward
    paper day updates it (`posterior`). With a handful of days the posterior is close to the prior:
    zero edge and crypto-sized volatility, so the band is wide. It narrows only as days accrue.

Simulation
    Each of `paths` Monte Carlo paths draws its own (mu, sigma^2) from the posterior (parameter
    uncertainty), then simulates daily returns mu + sigma * e with e Student-t (`innovation_df`
    degrees of freedom, scaled to unit variance: fat tails). Each day the fund's NAV becomes
    NAV * (1 + r) on the capital at risk (NAV minus any solvency reserve held in cash) minus the
    day's costs: fixed costs (monthly / 30.4375, from Settings or the .ini) plus variable costs (tokens), whose
    monthly level is drawn once per path from a lognormal with mean `variable_monthly` and sigma
    `variable_sigma`. Every 30 simulated days a tax provision of `tax_rate` times that period's
    positive trading income is set aside.

Closing (the precise definition the glossary repeats)
    A path *closes* on the first simulated day its NAV can no longer cover `close_reserve_months`
    months of operating costs (fixed plus the path's variable costs), and always when NAV <= 0. A
    NAV already below that level closes at month 0. Months to close = days / 30.4375. A path that
    never closes within `horizon_months` has no close time; a quantile that falls among those paths
    is reported as null ("beyond the horizon"). After closing a path's capital counts as 0.

Determinism
    numpy's default_rng(seed): the same inputs and seed give identical output.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

import numpy as np

from ..config import CeoSettings

YEAR = 365
MONTH_DAYS = 30.4375
TAX_PERIOD = 30
MIN_RETURN = -0.99


@dataclass(frozen=True)
class Posterior:
    """Normal-Inverse-Gamma posterior of the daily return: mu | s2 ~ N(m, s2 / kappa), s2 ~ IG(a, b)."""
    n: int
    m: float
    kappa: float
    a: float
    b: float

    def sigma2(self) -> float:
        """Posterior mean of the daily variance."""
        return self.b / (self.a - 1) if self.a > 1 else float('inf')

    def mean_sd(self) -> float:
        """Posterior standard deviation of mu (Student-t with 2a degrees of freedom)."""
        scale2 = self.b / (self.a * self.kappa)
        nu = 2 * self.a
        return math.sqrt(scale2 * nu / (nu - 2)) if nu > 2 else float('inf')


def prior_sigma(prior_vol_annual: float) -> float:
    return prior_vol_annual / math.sqrt(YEAR)


def prior_kappa(prior_days: float, prior_vol_annual: float, prior_edge_annual: float | None) -> float:
    if not prior_edge_annual:
        return float(prior_days)
    return (prior_sigma(prior_vol_annual) / (prior_edge_annual / YEAR)) ** 2


def posterior(returns, prior_days: float, prior_vol_annual: float, prior_edge_annual: float | None = None,
              prior_mean: float = 0.0) -> Posterior:
    x = np.asarray([float(v) for v in returns if v is not None and math.isfinite(float(v))], dtype=float)
    k0, a0 = prior_kappa(prior_days, prior_vol_annual, prior_edge_annual), float(prior_days) / 2
    b0 = a0 * prior_sigma(prior_vol_annual) ** 2
    n = len(x)
    if n == 0:
        return Posterior(0, float(prior_mean), k0, a0, b0)
    xbar = float(x.mean())
    ss = float(((x - xbar) ** 2).sum())
    kn = k0 + n
    return Posterior(n, (k0 * prior_mean + n * xbar) / kn, kn, a0 + n / 2,
                     b0 + ss / 2 + k0 * n * (xbar - prior_mean) ** 2 / (2 * kn))


# ------------------------------------------------------------------------------- Student-t CDF

def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction of the incomplete beta function (modified Lentz)."""
    tiny, qab, qap, qam = 1e-300, a + b, a + 1, a - 1
    c, d = 1.0, 1 - qab * x / qap
    d = 1 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c if abs(1 + aa / c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 + aa * d
        d = 1 / (d if abs(d) > tiny else tiny)
        c = 1 + aa / c if abs(1 + aa / c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-14:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """Regularised incomplete beta I_x(a, b)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    lbt = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    if x < (a + 1) / (a + b + 2):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1 - math.exp(lbt) * _betacf(b, a, 1 - x) / b


def t_cdf(t: float, df: float) -> float:
    if df > 1e5:
        return 0.5 * (1 + math.erf(t / math.sqrt(2)))
    tail = 0.5 * betainc(df / 2, 0.5, df / (df + t * t))
    return 1 - tail if t > 0 else tail


def p_gain(post: Posterior, log_value: float, days: int) -> float:
    """Posterior predictive chance that a holding now worth exp(log_value) times its cost is above its
    cost after `days` more days, its daily log returns following `post`: P(S > -log_value) where S, the
    sum of the next `days` daily returns, is Student-t with 2a degrees of freedom, location days * m and
    scale sqrt(b / a * (days + days^2 / kappa))."""
    days = max(1, int(days))
    loc = days * post.m
    scale = math.sqrt(post.b / post.a * (days + days * days / post.kappa))
    z = (-log_value - loc) / scale
    return 1 - t_cdf(z, 2 * post.a)


# ------------------------------------------------------------------------------- the forecast

def _months(x: float) -> float | None:
    return None if not math.isfinite(x) else round(float(x), 2)


def forecast(returns, nav: float, fixed_monthly: float, variable_monthly: float, settings: CeoSettings,
             run_at: dt.datetime, tax_rate: float = 0.0, cash_reserve: float = 0.0,
             variable_sigma: float | None = None) -> dict:
    """RunwayForecast fields. `returns` are the fund's daily forward paper returns, oldest first."""
    s = settings
    post = posterior(returns, s.prior_days, s.prior_vol_annual, s.prior_edge_annual)
    rng = np.random.default_rng(s.seed)
    P, days = s.paths, int(round(s.horizon_months * MONTH_DAYS))
    s2 = post.b / rng.gamma(post.a, 1.0, P)
    mu = rng.normal(post.m, np.sqrt(s2 / post.kappa))
    sig = variable_sigma if variable_sigma is not None else s.token_cost_uncertainty
    if variable_monthly > 0 and sig > 0:
        var_m = variable_monthly * np.exp(rng.normal(-sig * sig / 2, sig, P))
    else:
        var_m = np.full(P, float(variable_monthly))
    monthly = fixed_monthly + var_m
    daily_cost = monthly / MONTH_DAYS
    close_level = np.maximum(s.close_reserve_months * monthly, 0.0)
    df = s.innovation_df
    unit = math.sqrt((df - 2) / df)

    capital = np.full(P, float(nav))
    alive = ~((capital < close_level) | (capital <= 0))
    close_day = np.where(alive, np.inf, 0.0)
    month_days = [int(round(m * MONTH_DAYS)) for m in range(s.horizon_months + 1)]
    band_at = {d: i for i, d in enumerate(month_days)}
    band = np.zeros((len(month_days), P))
    band[0] = np.where(alive, capital, 0.0)
    period_income = np.zeros(P)
    for d in range(1, days + 1):
        e = rng.standard_t(df, P) * unit
        r = np.maximum(mu + np.sqrt(s2) * e, MIN_RETURN)
        at_risk = np.maximum(capital - cash_reserve, 0.0)
        income = at_risk * r
        period_income += income
        capital = capital + income - daily_cost
        if tax_rate > 0 and d % TAX_PERIOD == 0:
            capital -= tax_rate * np.maximum(period_income, 0.0)
            period_income[:] = 0.0
        closing = alive & ((capital < close_level) | (capital <= 0))
        close_day[closing] = d
        alive &= ~closing
        if d in band_at:
            band[band_at[d]] = np.where(alive, capital, 0.0)

    months = close_day / MONTH_DAYS
    q = np.quantile(months, [0.1, 0.5, 0.9], method='lower') if P else [np.inf] * 3
    p12 = float(np.mean(months <= 12.0))
    pct = np.percentile(band, [10, 50, 90], axis=1)
    band_out = [dict(month=m, p10=round(float(pct[0][m]), 2), p50=round(float(pct[1][m]), 2),
                     p90=round(float(pct[2][m]), 2)) for m in range(len(month_days))]
    return dict(run_at=run_at, horizon_months=s.horizon_months, median_months=_months(q[1]),
                p10_months=_months(q[0]), p90_months=_months(q[2]), p_close_12m=round(p12, 4),
                evidence_days=post.n, paths=P, seed=s.seed, prior=prior_text(s), band=band_out,
                note=note_text(post, s, fixed_monthly, variable_monthly))


def prior_text(s: CeoSettings) -> str:
    edge = (f'one standard deviation of the edge it allows is {s.prior_edge_annual:.0%} a year (worth '
            f'{prior_kappa(s.prior_days, s.prior_vol_annual, s.prior_edge_annual):,.0f} days of evidence on the mean)'
            if s.prior_edge_annual else f'worth {s.prior_days:g} days of evidence on the mean')
    return (f'Sceptical: the fund\'s daily net return is centred on zero edge; {edge}; volatility '
            f'{s.prior_vol_annual:.0%} a year, worth {s.prior_days:g} days of evidence; simulated days are Student-t '
            f'with {s.innovation_df:g} degrees of freedom (fat tails).')


def note_text(post: Posterior, s: CeoSettings, fixed_monthly: float, variable_monthly: float) -> str:
    n = post.n
    weight = n / post.kappa
    vol = math.sqrt(post.sigma2() * YEAR) if math.isfinite(post.sigma2()) else float('nan')
    parts = []
    if n == 0:
        parts.append('No forward paper days yet: this is the prior alone (zero edge), so the band is as wide as '
                     'the prior\'s volatility makes it.')
    else:
        parts.append(f'Based on {n} forward paper day{"s" if n != 1 else ""} against a prior worth '
                     f'{post.kappa - n:,.0f} days on the mean: the evidence carries {weight:.0%} of the weight.')
        if weight < 0.5:
            parts.append('That is little evidence, so the band is wide and centred near zero edge; it narrows only '
                         'as forward days accrue.')
        else:
            parts.append('The band reflects both the volatility and the remaining uncertainty about the edge.')
    if math.isfinite(vol):
        parts.append(f'Posterior volatility about {vol:.0%} a year; posterior mean daily return '
                     f'{post.m * 100:+.3f}% (\u00b1{post.mean_sd() * 100:.3f}%).'.replace('-', '\u2212'))
    if fixed_monthly + variable_monthly <= 0:
        parts.append('No costs are entered in Settings, so the fund can only close if NAV reaches zero.')
    parts.append('Income is paper: what the strategies would have earned live.')
    return ' '.join(parts)
