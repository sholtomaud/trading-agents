"""Work package 4: event text formats money as the client does: `−$344.58`, never `$-344.58`."""
import unittest

from trading_agents import trials as T
from trading_agents.source import RunDirSource

from tests.helpers import GOLDEN


class MoneyText(unittest.TestCase):
    def test_negative_amounts_put_a_minus_sign_before_the_dollar(self):
        self.assertEqual(T._money(-344.58), '−$344.58')
        self.assertEqual(T._money(-1234567.891), '−$1,234,567.89')

    def test_positive_and_zero_amounts_are_unchanged(self):
        self.assertEqual(T._money(9975.23), '$9,975.23')
        self.assertEqual(T._money(0.0), '$0.00')
        self.assertEqual(T._money(-0.001), '$0.00')  # rounds to zero: no sign, as the client does

    def test_a_losing_trade_event_reads_like_the_client(self):
        messages = [e.message for e in RunDirSource(GOLDEN).events()]
        self.assertIn('velez-agent hourly 5x closed long BTCUSDT at 47,682.11, P&L −$344.58 after fees.', messages)
        self.assertFalse([m for m in messages if '$-' in m])


if __name__ == '__main__':
    unittest.main()
