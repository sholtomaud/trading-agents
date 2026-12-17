"""Work packages 8 and 9: the [compute] section and the lab's [data] keys."""
import datetime as dt
import os
import tempfile
import unittest

from trading_agents import config


def load(text):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'c.ini')
        with open(path, 'w') as f:
            f.write(text)
        return config.load(path), d


class ComputeConfig(unittest.TestCase):
    def test_defaults_leave_the_pool_off(self):
        s = config.load(os.path.join(tempfile.gettempdir(), 'does-not-exist.ini'))
        c = s.compute
        self.assertFalse(c.enabled)
        self.assertEqual(c.max_workers, 0)
        self.assertEqual((c.min_cpu_headroom, c.min_mem_headroom), (0.25, 0.2))
        self.assertIsNone(c.quiet_hours)
        self.assertEqual(c.quiet_max_workers, 0)
        self.assertTrue(c.pause_on_battery)
        self.assertEqual(c.max_attempts, 3)
        self.assertEqual(s.lab_db, os.path.join(s.data_dir, 'lab.sqlite3'))
        self.assertEqual((s.universe_size, s.cache_max_gb), (50, 20.0))

    def test_values(self):
        s, d = load('[compute]\nenabled = true\nmax_workers = 3\nmin_cpu_headroom = 0.4\nmin_mem_headroom = 0.3\n'
                    'quiet_hours = 22:30-07:00\nquiet_max_workers = 1\npause_on_battery = no\nmax_attempts = 5\n'
                    'db = lab/jobs.db\n[data]\nuniverse_size = 120\ncache_max_gb = 2.5\n')
        c = s.compute
        self.assertTrue(c.enabled)
        self.assertEqual((c.max_workers, c.min_cpu_headroom, c.min_mem_headroom), (3, 0.4, 0.3))
        self.assertEqual(c.quiet_hours, (dt.time(22, 30), dt.time(7, 0)))
        self.assertEqual((c.quiet_max_workers, c.pause_on_battery, c.max_attempts), (1, False, 5))
        self.assertEqual(s.lab_db, os.path.join(d, 'lab', 'jobs.db'))
        self.assertEqual((s.universe_size, s.cache_max_gb), (120, 2.5))

    def test_bad_values_are_refused(self):
        for text in ('[compute]\nmin_cpu_headroom = 1.5\n', '[compute]\nmin_mem_headroom = -0.1\n',
                     '[compute]\nmax_workers = -1\n', '[compute]\nquiet_hours = 9-5\n',
                     '[compute]\nquiet_hours = 25:00-07:00\n', '[compute]\nmax_attempts = 0\n',
                     '[data]\nuniverse_size = 0\n', '[data]\ncache_max_gb = 0\n'):
            with self.subTest(text), self.assertRaises(ValueError):
                load(text)

    def test_example_file_documents_every_key(self):
        with open(os.path.join(config.SERVER_DIR, 'config.example.ini'), encoding='utf-8') as f:
            text = f.read()
        self.assertIn('[compute]', text)
        for key in ('enabled', 'max_workers', 'min_cpu_headroom', 'min_mem_headroom', 'quiet_hours',
                    'quiet_max_workers', 'pause_on_battery', 'max_attempts', 'db', 'universe_size', 'cache_max_gb'):
            self.assertRegex(text, rf'(?m)^{key} =')


if __name__ == '__main__':
    unittest.main()
