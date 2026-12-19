"""[costs] and [ceo]: the treasury's cost lines, the headline's alert thresholds and the runway forecast
(docs/ceo-plan.md, work packages 17 to 19)."""
import os
import tempfile
import unittest

from trading_agents import config


def load(text):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'c.ini')
        with open(path, 'w') as f:
            f.write(text)
        return config.load(path)


class CostsConfig(unittest.TestCase):
    def test_defaults_are_zero_placeholders(self):
        s = load('')
        c = s.costs
        self.assertEqual(c, config.CostSettings())
        self.assertEqual(config.Settings().costs, c)
        self.assertEqual((c.hosting_monthly, c.salary_monthly, c.tokens_monthly_budget, c.compute_monthly,
                          c.other_monthly, c.tax_provision_rate), (0.0, 0.0, 0.0, 0.0, 0.0, 0.0))
        self.assertEqual(c.currency, 'USD')
        self.assertFalse(c.configured)
        self.assertEqual(c.fixed_monthly, 0.0)

    def test_values(self):
        s = load('[costs]\nhosting_monthly = 120\nsalary_monthly = 8000\ntokens_monthly_budget = 300\n'
                 'compute_monthly = 40\nother_monthly = 50.5\ntax_provision_rate = 0.25\n')
        c = s.costs
        self.assertEqual((c.hosting_monthly, c.salary_monthly, c.tokens_monthly_budget, c.compute_monthly,
                          c.other_monthly, c.tax_provision_rate), (120.0, 8000.0, 300.0, 40.0, 50.5, 0.25))
        self.assertTrue(c.configured)
        self.assertAlmostEqual(c.fixed_monthly, 120 + 8000 + 40 + 50.5)
        self.assertNotIn('costs', s.extra)

    def test_bad_values_are_refused(self):
        for text in ('[costs]\nhosting_monthly = -1\n', '[costs]\nsalary_monthly = -5\n',
                     '[costs]\ntax_provision_rate = 1\n', '[costs]\ntax_provision_rate = -0.1\n',
                     '[costs]\ncurrency = EUR\n', '[costs]\ntokens_monthly_budget = -2\n'):
            with self.subTest(text), self.assertRaises(ValueError):
                load(text)


class CeoConfig(unittest.TestCase):
    def test_defaults_follow_the_plan(self):
        s = load('')
        c = s.ceo
        self.assertEqual(c, config.CeoSettings())
        self.assertEqual(config.Settings().ceo, c)
        self.assertEqual((c.p_close_12m_warn, c.runway_warn_months), (0.2, 6.0))
        self.assertEqual(c.negative_cash_flow_months, 2)
        self.assertEqual((c.drawdown_warn, c.drawdown_critical), (0.5, 0.8))
        self.assertEqual(c.benchmark_days, 90)
        self.assertEqual(c.default_reserve_months, 6.0)
        self.assertEqual((c.horizon_months, c.paths), (24, 2000))
        self.assertEqual((c.prior_days, c.prior_vol_annual, c.innovation_df), (30.0, 0.6, 4.0))
        self.assertEqual(c.db, '')
        self.assertEqual(s.ceo_db, os.path.join(s.data_dir, 'ceo.sqlite3'))
        self.assertNotIn('ceo', s.extra)

    def test_values(self):
        s = load('[ceo]\nhorizon_months = 36\npaths = 500\nseed = 7\nprior_days = 60\ndb = c.sqlite3\n'
                 'drawdown_warn = 0.4\n')
        c = s.ceo
        self.assertEqual((c.horizon_months, c.paths, c.seed, c.prior_days, c.drawdown_warn), (36, 500, 7, 60.0, 0.4))
        self.assertTrue(os.path.isabs(s.ceo_db) and s.ceo_db.endswith('c.sqlite3'))

    def test_bad_values_are_refused(self):
        for text in ('[ceo]\nhorizon_months = 11\n', '[ceo]\npaths = 10\n', '[ceo]\nprior_days = 0\n',
                     '[ceo]\nprior_vol_annual = 0\n', '[ceo]\ninnovation_df = 2\n',
                     '[ceo]\ndrawdown_warn = 0.9\n', '[ceo]\ndrawdown_critical = 1.5\n',
                     '[ceo]\np_close_12m_warn = 0.6\n', '[ceo]\nrunway_critical_months = 7\n',
                     '[ceo]\nnegative_cash_flow_months = 0\n', '[ceo]\nbenchmark_days = 1\n',
                     '[ceo]\ndefault_reserve_months = -1\n', '[ceo]\nclose_reserve_months = -1\n',
                     '[ceo]\ncheck_seconds = 0\n', '[ceo]\ntoken_cost_uncertainty = -1\n'):
            with self.subTest(text), self.assertRaises(ValueError):
                load(text)

    def test_example_files_document_every_key_and_say_costs_are_placeholders(self):
        for path in (os.path.join(config.SERVER_DIR, 'config.example.ini'),
                     os.path.join(config.REPO_ROOT, 'deploy', 'config.mac.ini')):
            with self.subTest(path):
                with open(path, encoding='utf-8') as f:
                    text = f.read()
                self.assertIn('[costs]', text)
                self.assertIn('not tax advice', text)
                self.assertIn('placeholder', text.lower())
                for key in config.DEFAULTS['costs']:
                    self.assertIn(key, text)
        with open(os.path.join(config.SERVER_DIR, 'config.example.ini'), encoding='utf-8') as f:
            text = f.read()
        self.assertIn('[ceo]', text)
        for key in config.DEFAULTS['ceo']:
            self.assertIn(key, text)


if __name__ == '__main__':
    unittest.main()


class EdgePriorConfig(unittest.TestCase):
    def test_default_and_bounds(self):
        self.assertEqual(load('').ceo.prior_edge_annual, 0.5)
        self.assertEqual(load('[ceo]\nprior_edge_annual = 0\n').ceo.prior_edge_annual, 0.0)  # 0: tied to prior_days
        with self.assertRaises(ValueError):
            load('[ceo]\nprior_edge_annual = -0.1\n')
