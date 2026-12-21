"""[assistant]: the assistant panel's model, effort, loop cap and token prices (docs/ceo-plan.md, work package 23)."""
import os
import tempfile
import unittest

from trading_agents import config


def load(text):
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'c.ini')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        return config.load(path)


class AssistantConfig(unittest.TestCase):
    def test_defaults(self):
        a = load('').assistant
        self.assertEqual(a, config.AssistantSettings())
        self.assertFalse(a.enabled)
        self.assertEqual((a.model, a.effort, a.max_iterations, a.max_tokens), ('claude-opus-5-5', 'low', 8, 16000))
        self.assertEqual((a.price_input_per_mtok, a.price_output_per_mtok, a.price_cache_read_per_mtok,
                          a.price_cache_write_per_mtok), (4.0, 20.0, 0.2, 5.0))

    def test_values(self):
        a = load('[assistant]\nenabled = true\nmodel = claude-sonnet-5-5\neffort = medium\nmax_iterations = 4\n'
                 'max_tokens = 8000\nprice_input_per_mtok = 3\nprice_output_per_mtok = 15\n'
                 'price_cache_read_per_mtok = 0.3\nprice_cache_write_per_mtok = 3.75\n').assistant
        self.assertEqual(a, config.AssistantSettings(enabled=True, model='claude-sonnet-5-5', effort='medium',
                                                     max_iterations=4, max_tokens=8000, price_input_per_mtok=3,
                                                     price_output_per_mtok=15, price_cache_read_per_mtok=0.3,
                                                     price_cache_write_per_mtok=3.75))

    def test_bad_values_are_refused(self):
        for text in ('[assistant]\nmodel =\n', '[assistant]\neffort = extreme\n', '[assistant]\nmax_iterations = 0\n',
                     '[assistant]\nmax_iterations = 100\n', '[assistant]\nmax_tokens = 0\n',
                     '[assistant]\nmax_tokens = 1000000\n', '[assistant]\nprice_input_per_mtok = -1\n',
                     '[assistant]\nprice_output_per_mtok = nan\n', '[assistant]\nprice_cache_write_per_mtok = inf\n',
                     '[assistant]\nenabled = maybe\n'):
            with self.subTest(text), self.assertRaises(ValueError):
                load(text)

    def test_example_files_document_every_key_and_hold_no_key(self):
        for path in (os.path.join(config.SERVER_DIR, 'config.example.ini'),
                     os.path.join(config.REPO_ROOT, 'deploy', 'config.mac.ini')):
            with self.subTest(path):
                with open(path, encoding='utf-8') as f:
                    text = f.read()
                self.assertIn('[assistant]', text)
                for key in config.DEFAULTS['assistant']:
                    self.assertIn(key, text)
                self.assertIn('ant auth login', text)
                self.assertNotIn('sk-ant', text)
                self.assertEqual(config.load(path).assistant.enabled, False)


if __name__ == '__main__':
    unittest.main()
