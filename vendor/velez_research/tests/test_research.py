#!/usr/bin/env python3
"""Fast checks for the research code. No network, no downloaded data: everything is synthetic.

    python research/tests/test_research.py      # or: make research-test
"""
import json, os, sys, tempfile, unittest
from types import SimpleNamespace
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix='velez-test-')
os.environ['VELEZ_RESEARCH_DATA'] = os.path.join(TMP, 'data')
os.environ['VELEZ_RESEARCH_OUT'] = os.path.join(TMP, 'out')
os.environ['VELEZ_BAR'] = '1h'
sys.path[:0] = [os.path.join(ROOT, 'realdata'), os.path.join(ROOT, 'report')]

import velez_report as rep   # noqa: E402

DAY_MS = 86_400_000

def synthetic_market(days=400, seed=0):
    """5m bars plus the rich-data files, written where the loaders look."""
    rng = np.random.default_rng(seed)
    d = os.environ['VELEZ_RESEARCH_DATA']; os.makedirs(d, exist_ok=True)
    n = days * 288; t = 1_600_000_000_000 // DAY_MS * DAY_MS + np.arange(n) * 300_000
    c = 20000 * np.exp(np.cumsum(rng.normal(0, 0.002, n)))
    o = np.r_[c[0], c[:-1]]; h = np.maximum(o, c) * 1.001; l = np.minimum(o, c) * 0.999
    v = rng.uniform(10, 20, n); tb = v * rng.uniform(0.3, 0.7, n)
    for sym in ('btcusdt', 'ethusdt'):
        np.save(os.path.join(d, f'{sym}_5m.npy'), np.column_stack([t, o, h, l, c, v, tb]))
    np.save(os.path.join(d, 'btcusdt_funding.npy'), np.column_stack([t[::96], rng.normal(1e-4, 1e-4, len(t[::96]))]))
    m = np.column_stack([t, rng.uniform(5e4, 6e4, n), rng.uniform(1e9, 2e9, n), rng.uniform(1, 3, n),
                         rng.uniform(0.8, 1.2, n), rng.uniform(1, 3, n), rng.uniform(0.5, 1.5, n)])
    np.save(os.path.join(d, 'btcusdt_metrics.npy'), m)
    np.save(os.path.join(d, 'btcusdt_premium.npy'), np.column_stack([t[11::12] + 300_000, rng.normal(0, 3e-4, n // 12)]))
    np.save(os.path.join(d, 'btcusdt_depth.npy'), np.column_stack([t, rng.uniform(-0.3, 0.3, n), rng.uniform(-0.2, 0.2, n)]))
    return t

class DeflatedSharpe(unittest.TestCase):
    def test_noise_is_not_an_edge(self):
        rng = np.random.default_rng(1)
        v = 10000 * np.exp(np.cumsum(np.r_[0, rng.normal(0, 0.02, 500)]))
        p, _ = rep.deflated_sharpe(v, 100, 1 / 500)
        self.assertLess(p, 0.9)

    def test_strong_edge_survives(self):
        rng = np.random.default_rng(2)
        v = 10000 * np.exp(np.cumsum(np.r_[0, rng.normal(0.004, 0.01, 1000)]))
        p, _ = rep.deflated_sharpe(v, 100, 1 / 1000)
        self.assertGreater(p, 0.99)

    def test_more_tries_raise_the_bar(self):
        self.assertGreater(rep.expected_max_sharpe(1000, 0.001), rep.expected_max_sharpe(10, 0.001))

    def test_gate2_and_report_agree(self):
        import gate2
        rng = np.random.default_rng(3)
        v = 10000 * np.exp(np.cumsum(np.r_[0, rng.normal(0.001, 0.02, 700)]))
        a, _, _ = gate2.deflated_sharpe(np.diff(np.log(v)), 40, 0.002)
        b, _ = rep.deflated_sharpe(v, 40, 0.002)
        self.assertAlmostEqual(a, b, places=9)

class Report(unittest.TestCase):
    def test_examples_and_selection_render(self):
        ex = os.path.join(ROOT, 'report', 'examples')
        run = json.load(open(os.path.join(ex, 'test_trend_1d.json')))
        run['selection'] = dict(trials=30, sharpe_variance=0.001); run['trade_count'] = 7; run['trades'] = []
        p = os.path.join(TMP, 'sel.json'); json.dump(run, open(p, 'w'))
        out = os.path.join(TMP, 'site')
        rep.main([os.path.join(ex, f) for f in sorted(os.listdir(ex))] + [p, '--out', out])
        page = open(os.path.join(out, 'sel.html')).read()
        self.assertIn('If you invest $10,000', page)
        self.assertIn('Chance the edge is real, after 30 designs tried', page)
        self.assertIn('<td>Trades</td><td>7</td>', page)
        self.assertIn('adjusted)', open(os.path.join(out, 'index.html')).read())

class Gate2Folds(unittest.TestCase):
    def test_windows_never_overlap_or_look_ahead(self):
        import gate2
        T = 1_600_000_000_000 // DAY_MS * DAY_MS + np.arange(2000 * 24) * 3_600_000
        eng = SimpleNamespace(T=T, DAY=24, start=5)
        a = SimpleNamespace(start=None, train_days=365, val_days=120, test_days=120)
        F = gate2.folds(eng, a)
        self.assertGreater(len(F), 5)
        for (tr, va, te) in F:
            self.assertTrue(tr[0] < tr[1] == va[0] < va[1] == te[0] < te[1] <= len(T))
            self.assertEqual(T[tr[0]] % DAY_MS, 0)
        for (_, _, t1), (_, _, t2) in zip(F, F[1:]):
            self.assertLessEqual(t1[1], t2[0])

    def test_stitch_chains_equity(self):
        import gate2
        d, e, b = gate2.stitch([(['a', 'b'], np.array([1.0, 2.0]), np.array([1.0, 1.0])),
                                (['b', 'c'], np.array([5.0, 10.0]), np.array([2.0, 4.0]))])
        self.assertEqual(d, ['a', 'b', 'c']); np.testing.assert_allclose(e, [1, 2, 4]); np.testing.assert_allclose(b, [1, 1, 2])

class RichDataNoLookahead(unittest.TestCase):
    def test_future_rows_do_not_change_past_inputs(self):
        t5 = synthetic_market()
        import rich_data
        t = t5[::12]   # 1h bar open times
        cols, labels = rich_data.build(t, 24, list(rich_data.RICH))
        X = np.stack(cols, 1)
        self.assertEqual(len(labels), X.shape[1])
        cut = len(t) // 2
        d = os.environ['VELEZ_RESEARCH_DATA']; rng = np.random.default_rng(9)
        for f in ('btcusdt_metrics.npy', 'btcusdt_premium.npy', 'btcusdt_depth.npy'):
            a = np.load(os.path.join(d, f)); later = a[:, 0] > t[cut]
            a[later, 1:] = rng.permutation(a[later, 1:]) * 3   # scramble everything stamped after bar `cut` opened
            np.save(os.path.join(d, f), a)
        X2 = np.stack(rich_data.build(t, 24, list(rich_data.RICH))[0], 1)
        np.testing.assert_array_equal(X[:cut + 1], X2[:cut + 1])
        self.assertFalse(np.array_equal(X[cut + 2:], X2[cut + 2:]))
        synthetic_market()   # restore

    def test_inputs_are_bounded(self):
        synthetic_market()
        import velez_gate as v
        _, _, _, X, labels, start = v.prepare('all,rich')
        self.assertEqual(X.shape[1], len(labels))
        self.assertTrue(np.isfinite(X).all()); self.assertLessEqual(np.abs(X).max(), 1.0)

if __name__ == '__main__':
    unittest.main(verbosity=2)
