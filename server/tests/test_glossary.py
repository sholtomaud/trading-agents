"""The glossary (ceo/glossary.py, work package 24): every indicator and standard measure, defined once."""
import unittest

from trading_agents.ceo import glossary as G
from trading_agents.models import GlossaryEntry

INDICATORS = ('runway', 'net_cash_flow', 'drawdown', 'return_vs_benchmark', 'directives')
MEASURES = ('nav', 'high_water_mark', 'mtd_return', 'qtd_return', 'ytd_return', 'since_inception_return',
            'volatility', 'sharpe', 'sortino', 'calmar', 'max_drawdown', 'drawdown_duration', 'beta',
            'correlation_btc', 'hit_rate', 'profit_factor', 'gross_exposure', 'net_exposure', 'leverage', 'var',
            'cvar', 'concentration', 'hhi', 'liquidity', 'cost_ratio', 'breakeven_return', 'cash_flow',
            'deflated_sharpe', 'forward_decay', 'strategy_half_life', 'graduation_rate', 'trials',
            'p_close_12m', 'solvency_reserve', 'liquid', 'tax_provision', 'paper', 'data_freshness',
            'token_spend', 'directive', 'alert', 'benchmark')


class Glossary(unittest.TestCase):
    def test_entries_are_valid_and_unique(self):
        entries = G.entries()
        keys = [e['key'] for e in entries]
        self.assertEqual(len(keys), len(set(keys)))
        for e in entries:
            with self.subTest(e['key']):
                GlossaryEntry.model_validate(e)
                self.assertGreater(len(e['definition']), 30)
                self.assertTrue(e['term'])

    def test_covers_the_indicators_and_the_drill_down_measures(self):
        keys = {e['key'] for e in G.entries()}
        for k in INDICATORS + MEASURES:
            self.assertIn(k, keys)

    def test_runway_says_exactly_when_the_fund_closes(self):
        r = G.get('runway')
        self.assertIn('close_reserve_months', r['definition'])
        self.assertIn('NAV', r['definition'])
        self.assertIn('paper', r['definition'])
        self.assertEqual(r['unit'], 'months')

    def test_formulas_for_the_ratios(self):
        self.assertIn('365', G.get('sharpe')['formula'])
        self.assertIn('NAV', G.get('cost_ratio')['formula'])
        self.assertIsNone(G.get('no-such-thing'))


if __name__ == '__main__':
    unittest.main()
