"""Book.exposure (fund.py): the fund's dollars in a strategy per dollar of its equity, used to itemise the
exchange fees inside trading income (ceo/treasury.py). Synthetic curves: mechanics only (AGENTS.md)."""
import unittest

from trading_agents import fund as B

from tests.test_fund_book import FS, day, rec, wobble


class Exposure(unittest.TestCase):
    def test_matches_the_traders_sleeves_and_weights(self):
        recs = [rec('a', wobble(20, 0.01)), rec('b', wobble(20, 0.002, phase=1))]
        book = B.build_book(recs, FS, 0.2)
        x = book.exposure('a')
        self.assertTrue(x)
        self.assertNotIn(day(0), x)
        # Nothing is ranked before min_days, so nothing is held until the close of day 5 decides.
        self.assertTrue(all(d > day(5) for d in x))
        # By hand for one day: sum over traders of sleeve(t-1) x weight(t-1) / strategy equity(t-1).
        fl = book.floors['directional']
        t = 10
        eq = dict(recs[0].equity)
        want = 0.0
        for tr in fl.traders:
            w = 0.0
            for d, ws, _ in tr['rebalances']:
                if d <= day(t - 1):
                    w = ws.get(0, 0.0)
            want += tr['sleeve'][t - 1] * w / eq[day(t - 1)]
        self.assertAlmostEqual(x[day(t)], want)
        self.assertEqual(book.exposure('nope'), {})


if __name__ == '__main__':
    unittest.main()
