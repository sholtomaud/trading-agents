"""The Playwright screenshots must render the same on a Mac (arm64) and in CI (x86-64).

Screenshot baselines only match when the browser build and the installed fonts are identical,
so the e2e stage starts from Microsoft's Playwright image for the exact @playwright/test version
the client pins, instead of installing Chromium and fonts with apt (whose font set drifts).

    python -m unittest discover -s tests
"""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


def e2e_stage(containerfile):
    """The lines of the stage named e2e, its FROM line first."""
    lines = containerfile.splitlines()
    start = next(i for i, l in enumerate(lines) if re.match(r'FROM\s+\S+\s+AS\s+e2e\b', l, re.I))
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith('FROM ')), len(lines))
    return lines[start:end]


class E2eImage(unittest.TestCase):
    def setUp(self):
        self.cf = read('client', 'Containerfile')
        self.pinned = json.loads(read('client', 'package.json'))['devDependencies']['@playwright/test']
        self.stage = e2e_stage(self.cf)

    def test_pinned_playwright_is_an_exact_version(self):
        self.assertRegex(self.pinned, r'^\d+\.\d+\.\d+$')

    def test_e2e_stage_starts_from_the_playwright_image_of_the_pinned_version(self):
        arg = re.search(r'^ARG PLAYWRIGHT_VERSION=(\S+)$', self.cf, re.M)
        self.assertIsNotNone(arg, 'client/Containerfile needs ARG PLAYWRIGHT_VERSION')
        self.assertEqual(arg.group(1), self.pinned)
        self.assertRegex(self.stage[0], r'^FROM mcr\.microsoft\.com/playwright:v\$\{PLAYWRIGHT_VERSION\}-noble AS e2e$')

    def test_browsers_and_fonts_come_only_from_that_image(self):
        body = '\n'.join(self.stage)
        self.assertNotIn('playwright install', body)
        self.assertNotIn('apt-get', body)

    def test_the_server_runs_on_the_same_python_as_production(self):
        body = '\n'.join(self.stage)
        self.assertRegex(body, r'COPY --from=python\S* /usr/local/lib/python\$\{PYTHON_VERSION\}')

    def test_baselines_can_be_regenerated_in_the_same_image(self):
        mk = read('client', 'Makefile')
        self.assertRegex(mk, r'(?m)^\.PHONY: e2e-update$')
        self.assertRegex(mk, r'(?m)^e2e-update: e2e-image\b')
        self.assertIn('--update-snapshots', mk)
        self.assertRegex(read('Makefile'), r'(?m)^e2e-update:')


if __name__ == '__main__':
    unittest.main()
