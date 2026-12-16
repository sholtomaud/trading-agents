"""Settings come from an .ini file read with configparser; relative paths resolve against the file."""
import os
import tempfile
import unittest

from trading_agents import config


class Config(unittest.TestCase):
    def test_defaults_without_a_file(self):
        s = config.load(os.path.join(tempfile.gettempdir(), 'does-not-exist.ini'))
        self.assertEqual((s.host, s.port, s.feed, s.static_dir), ('127.0.0.1', 8000, 'none', None))
        self.assertEqual(s.runs_dir, os.path.join(config.REPO_ROOT, 'fixtures', 'golden'))
        self.assertEqual((s.data_mode, s.market), ('stub', 'archive'))

    def test_example_file_matches_the_defaults(self):
        self.assertEqual(config.load(os.path.join(config.SERVER_DIR, 'config.example.ini')),
                         config.load(os.path.join(tempfile.gettempdir(), 'does-not-exist.ini')))

    def test_values_and_relative_paths(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'c.ini')
            with open(path, 'w') as f:
                f.write('[server]\nport = 9001\nstatic_dir = web\n[data]\ndir = state\n[feed]\nkind = Fake\n')
            s = config.load(path)
        self.assertEqual((s.port, s.feed), (9001, 'fake'))
        self.assertEqual(s.static_dir, os.path.join(d, 'web'))
        self.assertEqual(s.data_dir, os.path.join(d, 'state'))

    def test_store_mode_and_market(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'c.ini')
            with open(path, 'w') as f:
                f.write('[data]\nmode = Store\nmarket = fixtures\n')
            s = config.load(path)
        self.assertEqual((s.data_mode, s.market), ('store', 'fixtures'))

    def test_unknown_mode_or_market_is_refused(self):
        for text in ('[data]\nmode = cloud\n', '[data]\nmarket = nasdaq\n'):
            with self.subTest(text), tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, 'c.ini')
                with open(path, 'w') as f:
                    f.write(text)
                with self.assertRaises(ValueError):
                    config.load(path)


if __name__ == '__main__':
    unittest.main()
