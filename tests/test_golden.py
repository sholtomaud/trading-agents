"""The frozen candidates, replayed on the recorded fixtures, must match fixtures/golden/ exactly.

    python -m unittest discover -s tests

This is the oracle for the live engine: a step-by-step replay of the same bars must
produce the same equity marks, to the cent.
"""
import glob, hashlib, json, os, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import fixtures  # noqa: E402


class FixturesIntact(unittest.TestCase):
    def test_market_files_match_manifest(self):
        manifest = json.load(open(os.path.join(fixtures.MARKET, 'manifest.json')))
        for name, digest in manifest['sha256'].items():
            data = open(os.path.join(fixtures.MARKET, name), 'rb').read()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest, name)


class GoldenReplay(unittest.TestCase):
    def test_batch_replay_matches_golden(self):
        golden = {os.path.basename(p): json.load(open(p)) for p in glob.glob(os.path.join(fixtures.GOLDEN, 'forward_*.json'))}
        self.assertEqual(len(golden), 3)
        with tempfile.TemporaryDirectory() as out:
            got = fixtures.replay_all(out)
        self.assertEqual(sorted(got), sorted(golden))
        for name in golden:
            with self.subTest(name):
                self.assertEqual(got[name]['equity'], golden[name]['equity'])
                self.assertEqual(got[name]['trades'], golden[name]['trades'])
                self.assertEqual(got[name], golden[name])


if __name__ == '__main__':
    unittest.main(verbosity=2)
