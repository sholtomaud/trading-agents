"""Every glossary key the client asks for exists (issue #10).

The client points at glossary entries in two ways: by key in its markup (`glossary: 'sharpe'`,
`glossaryAttrs('nav')`, `data-glossary="..."`), and through its label map
(client/src/services/glossary-labels.ts), which gives every column header, tile label and fact
label the pages show a key. A key with no entry shows "No definition in the glossary yet" on hover,
which is what the owner saw, so this test reads the client's source and checks each key here.
"""
import pathlib
import re
import unittest

from trading_agents.ceo import glossary as G

CLIENT = pathlib.Path(__file__).resolve().parents[2] / 'client' / 'src'
KEY_PATTERNS = (
    re.compile(r"glossary:\s*'([a-z0-9_]+)'"),
    re.compile(r"glossaryAttrs\('([a-z0-9_]+)'\)"),
    re.compile(r'data-glossary="([a-z0-9_]+)"'),
)
LABEL_ENTRY = re.compile(r"^\s*'((?:[^'\\]|\\.)+)':\s*'([a-z0-9_]+)',?\s*$", re.M)


def client_keys() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in CLIENT.rglob('*'):
        if path.suffix not in ('.ts', '.html'):
            continue
        text = path.read_text()
        for pattern in KEY_PATTERNS:
            for key in pattern.findall(text):
                found.setdefault(key, set()).add(path.name)
    return found


def label_map() -> dict[str, str]:
    text = (CLIENT / 'services' / 'glossary-labels.ts').read_text()
    body = text[text.index('export const LABEL_KEYS'):]
    body = body[:body.index('};')]
    return {label.replace("\\'", "'"): key for label, key in LABEL_ENTRY.findall(body)}


class ClientGlossaryKeys(unittest.TestCase):
    def test_every_key_in_the_client_markup_has_an_entry(self):
        keys = {e['key'] for e in G.entries()}
        found = client_keys()
        self.assertTrue(found)
        for key, files in sorted(found.items()):
            with self.subTest(key=key):
                self.assertIn(key, keys, f'{key} (used in {", ".join(sorted(files))}) has no glossary entry')

    def test_every_label_in_the_label_map_has_an_entry(self):
        keys = {e['key'] for e in G.entries()}
        labels = label_map()
        self.assertGreater(len(labels), 80)
        for label, key in sorted(labels.items()):
            with self.subTest(label=label):
                self.assertIn(key, keys, f'the label {label!r} points at {key}, which has no entry')

    def test_the_concepts_a_newcomer_meets_are_defined(self):
        keys = {e['key'] for e in G.entries()}
        for k in ('strategy', 'trader', 'trader_style', 'floor', 'room', 'trainee', 'candidate', 'gate',
                  'forward_paper', 'backtest', 'warming_up', 'probation', 'retired', 'seed', 'family',
                  'validation_sharpe', 'train_sharpe', 'test_window', 'rank', 'leaderboard'):
            self.assertIn(k, keys)


if __name__ == '__main__':
    unittest.main()
