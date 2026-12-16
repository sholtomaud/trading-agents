#!/usr/bin/env python3
"""Investor report for velez-agent strategy runs.

Reads one or more velez-run/v1 JSON files (format: RUN_FORMAT.md) and writes a static,
self-contained HTML page per run plus an index.html, ready for GitHub Pages.

    python velez_report.py runs/*.json --out site --tax-rate 0.25 --cash-rate 0.04

Headline: "If you invest $10,000, the agents trade for X days and return ±$Y."
Uncertainty is Bayesian: a Bayesian bootstrap (Rubin 1981) over the run's daily returns
gives a posterior for the expected daily return; the posterior predictive for an X-day
holding gives the probability of a loss and a 90% credible range for the outcome.
"""
import argparse, datetime as dt, html, json, math, os, sys
from statistics import NormalDist
import numpy as np

DRAWS = 4000

# ----------------------------------------------------------------------------- input

def load_run(path):
    r = json.load(open(path))
    if r.get('schema') != 'velez-run/v1':
        raise SystemExit(f'{path}: expected schema "velez-run/v1", got {r.get("schema")!r}')
    for key in ('strategy', 'window', 'start_capital', 'equity'):
        if key not in r:
            raise SystemExit(f'{path}: missing "{key}"')
    if len(r['equity']) < 2:
        raise SystemExit(f'{path}: equity needs at least 2 daily points')
    return r

def series(points):
    dates = [p[0] for p in points]
    vals = np.array([float(p[1]) for p in points])
    return dates, vals

# ----------------------------------------------------------------------------- metrics

def max_drawdown(v):
    return float(1 - (v / np.maximum.accumulate(v)).min())

def sharpe(v):
    r = v[1:] / v[:-1] - 1
    return float(r.mean() / r.std() * math.sqrt(365)) if r.std() > 0 else 0.0

def days_between(a, b):
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days

def expected_max_sharpe(n_trials, var):
    """Expected best daily Sharpe among n_trials no-edge strategies (Bailey & Lopez de Prado 2014)."""
    if n_trials < 2:
        return 0.0
    Z = NormalDist().inv_cdf; g = 0.5772156649
    return math.sqrt(var) * ((1 - g) * Z(1 - 1 / n_trials) + g * Z(1 - 1 / (n_trials * math.e)))

def deflated_sharpe(v, n_trials, var):
    """Probability the true Sharpe beats the best that n_trials no-edge tries would show by luck."""
    r = np.log(np.maximum(v[1:], 1e-9) / np.maximum(v[:-1], 1e-9))
    if len(r) < 3 or r.std() == 0:
        return 0.0, 0.0
    sr = r.mean() / r.std(); z = (r - r.mean()) / r.std()
    skew, kurt = float((z ** 3).mean()), float((z ** 4).mean())
    sr0 = expected_max_sharpe(n_trials, max(var, 1.0 / len(r)))
    den = math.sqrt(max(1 - skew * sr + (kurt - 1) / 4 * sr * sr, 1e-9))
    return NormalDist().cdf((sr - sr0) * math.sqrt(len(r) - 1) / den), sr0

def bayes(v, bench, horizon, cap, seed=7, haircut=0.0):
    """Bayesian bootstrap over daily log returns.

    Returns posterior P(expected return < 0), predictive P(loss over `horizon` days),
    a 90% predictive interval on the dollar outcome, and P(strategy's expected daily
    return beats the benchmark's)."""
    rng = np.random.default_rng(seed)
    lr = np.log(np.maximum(v[1:], 1e-9) / np.maximum(v[:-1], 1e-9)) - haircut
    n = len(lr)
    w = rng.dirichlet(np.ones(n), DRAWS)                        # posterior weights over observed days
    mean_post = w @ lr                                          # posterior of expected daily log return
    # predictive: for each posterior draw, sample `horizon` days from that weighted distribution
    idx = np.array([rng.choice(n, size=horizon, p=wi) for wi in w])
    outcome = cap * np.exp(lr[idx].sum(1)) - cap
    res = dict(p_negative_drift=float((mean_post < 0).mean()),
               p_loss=float((outcome < 0).mean()),
               ci90=(float(np.percentile(outcome, 5)), float(np.percentile(outcome, 95))),
               median=float(np.median(outcome)), outcomes=outcome, n_days=n)
    if bench is not None and len(bench) == len(v):
        lb = np.log(bench[1:] / bench[:-1])
        res['p_beats_benchmark'] = float(((w @ (lr - lb)) > 0).mean())
    return res

def summarise(r, tax_rate, cash_rate):
    cap = float(r['start_capital'])
    dates, v = series(r['equity'])
    bench = None
    if r.get('benchmark', {}).get('equity'):
        bd, bv = series(r['benchmark']['equity'])
        bench = bv if bd == dates else None
        bench_final = float(bv[-1])
    else:
        bench_final = None
    days = days_between(dates[0], dates[-1])
    final = float(v[-1] / v[0] * cap)
    pnl = final - cap
    tax = max(0.0, pnl) * tax_rate
    after_tax = pnl - tax
    trades = r.get('trades') or []
    n_trades = int(r.get('trade_count', len(trades)))
    fees = sum(float(t.get('fee') or 0) for t in trades)
    closed = [t for t in trades if t.get('pnl') is not None]
    win = (sum(1 for t in closed if t['pnl'] > 0) / len(closed)) if closed else None
    npv = final / (1 + cash_rate) ** (days / 365) - cap
    cash_final = cap * (1 + cash_rate) ** (days / 365)
    b = bayes(v, bench, max(days, 1), cap)
    sel = r.get('selection') or {}
    if sel.get('trials'):
        # selection-adjusted: take off the daily return that luck alone would give the best of N designs
        lr = np.log(np.maximum(v[1:], 1e-9) / np.maximum(v[:-1], 1e-9))
        dsr, sr0 = deflated_sharpe(v, int(sel['trials']), float(sel.get('sharpe_variance', 0)))
        adj = bayes(v, bench, max(days, 1), cap, haircut=sr0 * float(lr.std()))
        b['selection'] = dict(trials=int(sel['trials']), deflated_sharpe=dsr, luck_sharpe=sr0 * math.sqrt(365),
                              p_loss=adj['p_loss'], ci90=adj['ci90'])
    return dict(cap=cap, dates=dates, v=v / v[0] * cap, bench=None if bench is None else bench / bench[0] * cap,
                days=days, final=final, pnl=pnl, tax=tax, after_tax=after_tax, fees=fees,
                trades=n_trades, closed=len(closed), win=win, sharpe=sharpe(v), mdd=max_drawdown(v),
                bench_pnl=None if bench_final is None else bench_final / series(r['benchmark']['equity'])[1][0] * cap - cap,
                bench_mdd=None if bench is None else max_drawdown(bench),
                npv=npv, cash_pnl=cash_final - cap, bayes=b)

# ----------------------------------------------------------------------------- html

def money(x, sign=True):
    s = f'${abs(x):,.0f}'
    return (('+' if x >= 0 else '−') + s) if sign else s

def pct(x, sign=False):
    return (('+' if x >= 0 else '−') if sign else ('' if x >= 0 else '−')) + f'{abs(x) * 100:.1f}%'

CSS = """
:root{--bg:#fbfaf8;--fg:#1d1d1b;--muted:#6b6a66;--card:#ffffff;--line:#e6e3dd;--strat:#2f6fdb;--bench:#a09d96;--gain:#1f8a4c;--loss:#c0392b;--band:#2f6fdb22}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#151514;--fg:#ecebe7;--muted:#9c9a94;--card:#1e1e1c;--line:#33322f;--strat:#79a6ff;--bench:#77746e;--gain:#4cc283;--loss:#ff7a6b;--band:#79a6ff2e}}
:root[data-theme=dark]{--bg:#151514;--fg:#ecebe7;--muted:#9c9a94;--card:#1e1e1c;--line:#33322f;--strat:#79a6ff;--bench:#77746e;--gain:#4cc283;--loss:#ff7a6b;--band:#79a6ff2e}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif}
main{max-width:920px;margin:0 auto;padding:28px 16px 64px}h1{font-size:15px;font-weight:600;color:var(--muted);margin:0 0 6px;letter-spacing:.02em;text-transform:uppercase}
.hero{font-size:28px;line-height:1.25;font-weight:650;margin:0 0 8px}.gain{color:var(--gain)}.loss{color:var(--loss)}.muted{color:var(--muted)}
.banner{border:1px solid var(--line);border-left:4px solid var(--loss);background:var(--card);padding:10px 14px;border-radius:8px;margin:14px 0;font-size:14px}
.banner.ok{border-left-color:var(--gain)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;margin:18px 0}
.tile{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}.tile .k{font-size:12px;color:var(--muted)}.tile .v{font-size:22px;font-weight:650;margin-top:2px}.tile .s{font-size:12px;color:var(--muted)}
section{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;margin:16px 0}h2{font-size:16px;margin:0 0 10px}
svg{width:100%;height:auto;display:block}.legend{display:flex;gap:16px;font-size:13px;color:var(--muted);margin-bottom:6px;flex-wrap:wrap}.sw{display:inline-block;width:12px;height:3px;border-radius:2px;margin-right:6px;vertical-align:middle}
table{width:100%;border-collapse:collapse;font-size:14px}td,th{padding:6px 4px;border-bottom:1px solid var(--line);text-align:right}td:first-child,th:first-child{text-align:left}th{color:var(--muted);font-weight:500}
.scroll{overflow-x:auto}a{color:var(--strat)}footer{font-size:12px;color:var(--muted);margin-top:24px}
"""

def line_chart(dates, s, b, w=860, h=260):
    pad_l, pad_r, pad_t, pad_b = 56, 10, 10, 26
    vals = np.concatenate([s] + ([b] if b is not None else []))
    lo, hi = float(vals.min()), float(vals.max())
    lo, hi = lo - (hi - lo) * 0.05, hi + (hi - lo) * 0.05 or lo + 1
    n = len(s)
    X = lambda i: pad_l + (w - pad_l - pad_r) * i / max(n - 1, 1)
    Y = lambda y: pad_t + (h - pad_t - pad_b) * (1 - (y - lo) / (hi - lo))
    def path(arr):
        return 'M' + ' L'.join(f'{X(i):.1f},{Y(float(y)):.1f}' for i, y in enumerate(arr))
    grid = []
    for k in range(5):
        y = lo + (hi - lo) * k / 4
        grid.append(f'<line x1="{pad_l}" x2="{w - pad_r}" y1="{Y(y):.1f}" y2="{Y(y):.1f}" stroke="var(--line)"/>'
                    f'<text x="{pad_l - 6}" y="{Y(y) + 4:.1f}" text-anchor="end" font-size="11" fill="var(--muted)">${y:,.0f}</text>')
    ticks = []
    for k in range(5):
        i = round((n - 1) * k / 4)
        anchor = 'start' if k == 0 else 'end' if k == 4 else 'middle'
        ticks.append(f'<text x="{X(i):.1f}" y="{h - 6}" text-anchor="{anchor}" font-size="11" fill="var(--muted)">{dates[i]}</text>')
    base = f'<line x1="{pad_l}" x2="{w - pad_r}" y1="{Y(s[0]):.1f}" y2="{Y(s[0]):.1f}" stroke="var(--muted)" stroke-dasharray="3 4"/>'
    bl = f'<path d="{path(b)}" fill="none" stroke="var(--bench)" stroke-width="1.6"/>' if b is not None else ''
    return (f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Value of $10,000 over time">{"".join(grid)}{base}{bl}'
            f'<path d="{path(s)}" fill="none" stroke="var(--strat)" stroke-width="2.2"/>{"".join(ticks)}</svg>')

def hist_chart(outcomes, ci, w=860, h=200):
    pad_l, pad_r, pad_t, pad_b = 20, 20, 10, 28
    lo, hi = np.percentile(outcomes, 0.5), np.percentile(outcomes, 99.5)
    if hi <= lo: hi = lo + 1
    bins = np.linspace(lo, hi, 41)
    cnt, _ = np.histogram(np.clip(outcomes, lo, hi), bins)
    X = lambda x: pad_l + (w - pad_l - pad_r) * (x - lo) / (hi - lo)
    top = cnt.max() or 1
    bars = []
    for i, c in enumerate(cnt):
        x0, x1 = X(bins[i]), X(bins[i + 1])
        hh = (h - pad_t - pad_b) * c / top
        col = 'var(--loss)' if bins[i + 1] <= 0 else 'var(--gain)'
        bars.append(f'<rect x="{x0 + .5:.1f}" y="{h - pad_b - hh:.1f}" width="{max(x1 - x0 - 1, .5):.1f}" height="{hh:.1f}" fill="{col}" opacity=".75"/>')
    band = f'<rect x="{X(ci[0]):.1f}" y="{pad_t}" width="{X(ci[1]) - X(ci[0]):.1f}" height="{h - pad_t - pad_b}" fill="var(--band)"/>'
    zero = (f'<line x1="{X(0):.1f}" x2="{X(0):.1f}" y1="{pad_t}" y2="{h - pad_b}" stroke="var(--fg)" stroke-dasharray="3 3"/>'
            f'<text x="{X(0):.1f}" y="{h - 8}" text-anchor="middle" font-size="11" fill="var(--fg)">$0</text>') if lo < 0 < hi else ''
    lab = (f'<text x="{X(ci[0]):.1f}" y="{h - 8}" text-anchor="middle" font-size="11" fill="var(--muted)">{money(ci[0])}</text>'
           f'<text x="{X(ci[1]):.1f}" y="{h - 8}" text-anchor="middle" font-size="11" fill="var(--muted)">{money(ci[1])}</text>')
    return f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Range of possible outcomes">{band}{"".join(bars)}{zero}{lab}</svg>'

WINDOW_NOTE = {
    'forward': ('ok', 'Forward test: every day shown is data that did not exist when this strategy was frozen. This is the closest thing to live results.'),
    'test': ('warn', 'Held-out test: these days were never used to train or pick the strategy, but they have now been looked at, so repeated testing on this window loses value.'),
    'validation': ('warn', 'Validation window: this data was used to pick the strategy, so results here are optimistic.'),
    'train': ('warn', 'Training window: the strategy was fitted to this data. These numbers say almost nothing about the future.'),
}

def sel_tiles(b):
    s = b.get('selection')
    if not s:
        return ''
    return (f'<div class="tile"><div class="k">Chance the edge is real, after {s["trials"]:,} designs tried</div>'
            f'<div class="v">{s["deflated_sharpe"] * 100:.0f}%</div><div class="s">deflated Sharpe; luck alone gives Sharpe {s["luck_sharpe"]:.2f}</div></div>'
            f'<div class="tile"><div class="k">Chance of a loss, adjusted for {s["trials"]:,} designs tried</div>'
            f'<div class="v">{s["p_loss"] * 100:.0f}%</div><div class="s">90% range {money(s["ci90"][0])} to {money(s["ci90"][1])}</div></div>')

def caveat_banner(r):
    """Later evidence that overrides this window, e.g. a walk-forward test of the same design."""
    c = (r.get('caveat') or '').strip()
    return f'<div class="banner"><b>Read this first.</b> {html.escape(c)}</div>' if c else ''

def page(r, m, tax_rate, cash_rate):
    b = m['bayes']
    cls = 'gain' if m['pnl'] >= 0 else 'loss'
    kind = r['window']['kind']
    tone, note = WINDOW_NOTE.get(kind, ('warn', f'Window kind: {kind}.'))
    extra = ''
    if m['trades'] == 0:
        extra = '<div class="banner">No trades in this window, so the strategy has stayed in cash. The probabilities below say nothing about how it trades yet.</div>'
    elif b['n_days'] < 60:
        extra = f'<div class="banner">Only {b["n_days"]} days of results so far. Probabilities from a record this short are very uncertain and will move a lot as days are added.</div>'
    trials = r.get('trials')
    if trials and kind != 'forward':
        note += f' It was picked from {trials:,} strategies tried, which inflates backtest results.'
    bench_line = ''
    if m['bench_pnl'] is not None:
        bc = 'gain' if m['bench_pnl'] >= 0 else 'loss'
        bench_line = f'Holding BTC over the same days: <b class="{bc}">{money(m["bench_pnl"])}</b> ({pct(m["bench_pnl"] / m["cap"], True)}).'
    beats = f'<div class="tile"><div class="k">Chance it beats holding BTC</div><div class="v">{b["p_beats_benchmark"] * 100:.0f}%</div><div class="s">posterior, expected daily return</div></div>' if 'p_beats_benchmark' in b else ''
    rows = [
        ('Final value', money(m['final'], False), money(m['bench_pnl'] + m['cap'], False) if m['bench_pnl'] is not None else '—'),
        ('Gain / loss after fees', money(m['pnl']), money(m['bench_pnl']) if m['bench_pnl'] is not None else '—'),
        ('Fees paid', money(m['fees'], False), '—'),
        (f'Estimated tax ({tax_rate * 100:.0f}% of net gain)', money(-m['tax']) if m['tax'] else '$0', money(-max(0, m['bench_pnl']) * tax_rate) if m['bench_pnl'] is not None and m['bench_pnl'] > 0 else '$0'),
        ('Gain / loss after fees and tax', money(m['after_tax']), money(m['bench_pnl'] - max(0, m['bench_pnl']) * tax_rate) if m['bench_pnl'] is not None else '—'),
        (f'Net present value (cash at {cash_rate * 100:.1f}%/yr)', money(m['npv']), money((m['bench_pnl'] + m['cap']) / (1 + cash_rate) ** (m['days'] / 365) - m['cap']) if m['bench_pnl'] is not None else '—'),
        ('Worst drop from a peak', pct(m['mdd']), pct(m['bench_mdd']) if m['bench_mdd'] is not None else '—'),
        ('Sharpe ratio (annualised)', f'{m["sharpe"]:.2f}', f'{sharpe(m["bench"]):.2f}' if m['bench'] is not None else '—'),
        ('Trades', f'{m["trades"]:,}', '1'),
        ('Winning trades', pct(m['win']) if m['win'] is not None else '—', '—'),
    ]
    trs = ''.join(f'<tr><td>{html.escape(a)}</td><td>{x}</td><td>{y}</td></tr>' for a, x, y in rows)
    cfg = ', '.join(f'{html.escape(str(k))}={html.escape(str(v))}' for k, v in (r.get('config') or {}).items() if not isinstance(v, (dict, list)))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(r['strategy'])}</title><style>{CSS}</style></head><body><main>
<h1>{html.escape(r['strategy'])} · {html.escape(kind)} window</h1>
<p class="hero">If you invest $10,000, the agents trade for {m['days']:,} days ({r['window']['start']} to {r['window']['end']}) and return <span class="{cls}">{money(m['pnl'] / m['cap'] * 10000)}</span> after fees.</p>
<p class="muted">{bench_line} After an estimated {tax_rate * 100:.0f}% tax on net gains: <b>{money(m['after_tax'] / m['cap'] * 10000)}</b>.</p>
{caveat_banner(r)}
<div class="banner {tone}">{html.escape(note)}</div>
{extra}
<div class="grid">
<div class="tile"><div class="k">Chance of losing money over {m['days']:,} days</div><div class="v">{b['p_loss'] * 100:.0f}%</div><div class="s">Bayesian posterior predictive</div></div>
<div class="tile"><div class="k">90% credible range for the outcome</div><div class="v" style="font-size:18px">{money(b['ci90'][0])} to {money(b['ci90'][1])}</div><div class="s">on $10,000 over {m['days']:,} days</div></div>
{beats}
<div class="tile"><div class="k">Worst drop from a peak</div><div class="v">{pct(m['mdd'])}</div><div class="s">BTC: {pct(m['bench_mdd']) if m['bench_mdd'] is not None else '—'}</div></div>
{sel_tiles(b)}
</div>
<section><h2>Value of $10,000</h2><div class="legend"><span><i class="sw" style="background:var(--strat)"></i>{html.escape(r['strategy'])}</span><span><i class="sw" style="background:var(--bench)"></i>{html.escape((r.get('benchmark') or {}).get('name', 'Benchmark'))}</span></div>
{line_chart(m['dates'], m['v'], m['bench'])}</section>
<section><h2>What could happen over another {m['days']:,} days</h2>
<p class="muted">Each bar counts simulated outcomes for $10,000. The shaded band is the 90% credible range. Red is a loss.</p>
{hist_chart(b['outcomes'], b['ci90'])}</section>
<section><h2>Strategy vs holding BTC</h2><div class="scroll"><table><tr><th></th><th>Strategy</th><th>Hold BTC</th></tr>{trs}</table></div></section>
<section><h2>How to read the probabilities</h2>
<p>The chance of a loss and the credible range come from a Bayesian bootstrap of the {b['n_days']:,} daily returns in this window. Each of {DRAWS:,} posterior draws reweights the observed days, and a {m['days']:,}-day path is sampled from it. This captures uncertainty about how good the strategy really is, given a short record. It assumes future days look like the days observed, so it cannot anticipate a market unlike this window. Treat it as a floor on the true uncertainty.</p>
<p>When a run says how many designs were tried before it was picked, two more numbers appear. The deflated Sharpe ratio (Bailey &amp; López de Prado, 2014) is the probability that the strategy's true Sharpe beats the best Sharpe that many tries of a no-edge strategy would show by luck. The adjusted chance of a loss repeats the bootstrap after taking that luck out of every day's return.</p>
<p class="muted">Tax is a flat estimate on net gain at the end of the window, not advice. It ignores carried-forward losses, holding-period discounts and timing. Net present value discounts the final value at the cash rate.</p></section>
<footer>Config: {cfg or '—'} · Generated {dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} by research/report/velez_report.py</footer>
</main></body></html>"""

def index_page(items, note=''):
    caveats = ''.join(f'<div class="banner">⚠ <b>{html.escape(r["strategy"])}</b> ({html.escape(r["window"]["kind"])} window): {html.escape(r["caveat"])}</div>'
                      for _, r, _ in items if (r.get('caveat') or '').strip())
    rows = ''.join(
        f'<tr><td><a href="{html.escape(f)}">{html.escape(r["strategy"])}</a>{" ⚠" if r.get("caveat") else ""}</td><td>{html.escape(r["window"]["kind"])}</td>'
        f'<td>{r["window"]["start"]} → {r["window"]["end"]}</td><td class="{"gain" if m["pnl"] >= 0 else "loss"}">{money(m["pnl"] / m["cap"] * 10000)}</td>'
        f'<td>{money(m["bench_pnl"] / m["cap"] * 10000) if m["bench_pnl"] is not None else "—"}</td><td>{m["bayes"]["p_loss"] * 100:.0f}%{(" (" + format(m["bayes"]["selection"]["p_loss"] * 100, ".0f") + "% adjusted)") if "selection" in m["bayes"] else ""}</td></tr>'
        for f, r, m in items)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Velez strategy reports</title><style>{CSS}</style></head><body><main>
<h1>velez-agent</h1><p class="hero">Strategy reports</p>
<p class="muted">Every figure is for $10,000 invested over the window shown, after fees. Forward windows are the only ones that use data the strategy could not have seen.</p>
{'<div class="banner ok">' + html.escape(note) + '</div>' if note else ''}
{caveats}
<section class="scroll"><table><tr><th>Strategy</th><th>Window</th><th>Dates</th><th>Return on $10,000</th><th>Hold BTC</th><th>Chance of a loss</th></tr>{rows}</table></section>
<footer>Generated {dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}</footer></main></body></html>"""

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('runs', nargs='+', help='velez-run/v1 JSON files (missing paths are skipped)')
    ap.add_argument('--note', default='', help='a line shown at the top of index.html')
    ap.add_argument('--out', default='site', help='output directory (default: site)')
    ap.add_argument('--tax-rate', type=float, default=float(os.environ.get('VELEZ_TAX_RATE', 0.25)),
                    help='flat tax on net gains (default 0.25, matching TradingCostConfig.taxProvisionRate)')
    ap.add_argument('--cash-rate', type=float, default=float(os.environ.get('VELEZ_CASH_RATE', 0.04)),
                    help='annual cash rate for net present value (default 0.04)')
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    items = []
    for p in a.runs:
        if not os.path.exists(p):
            print(f'skipping {p}: not found'); continue
        r = load_run(p)
        m = summarise(r, a.tax_rate, a.cash_rate)
        name = os.path.splitext(os.path.basename(p))[0] + '.html'
        open(os.path.join(a.out, name), 'w').write(page(r, m, a.tax_rate, a.cash_rate))
        items.append((name, r, m))
        print(f'{name}: $10,000 -> {money(m["pnl"] / m["cap"] * 10000)} over {m["days"]} days, '
              f'P(loss)={m["bayes"]["p_loss"]:.0%}, 90% CI {money(m["bayes"]["ci90"][0])} to {money(m["bayes"]["ci90"][1])}')
    items.sort(key=lambda x: (x[1]['window']['kind'] != 'forward', x[1]['strategy']))
    open(os.path.join(a.out, 'index.html'), 'w').write(index_page(items, a.note))
    print(f'wrote {len(items)} report(s) and index.html to {a.out}/')

if __name__ == '__main__':
    main()
