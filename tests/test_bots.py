"""The scheduled bots: their triggers, permissions, pinned actions and where they may push.

    python -m unittest discover -s tests

Workflows are checked as text (the standard library has no YAML parser). The rules are the
plan's "Scheduled bots" section and AGENTS.md: ubuntu-latest, under five minutes, least
privilege, actions pinned to full SHAs, a manual trigger, and never a push to main.
"""
import glob, os, re, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOWS = os.path.join(ROOT, '.github', 'workflows')
BOTS = ('paper-data.yml', 'fixture-refresh.yml')


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding='utf-8') as f:
        return f.read()


def _workflow(name):
    return _read('.github', 'workflows', name)


def _pushes(text):
    """Every `git push` command in a workflow, joined across shell line continuations."""
    joined = re.sub(r'\\\n\s*', ' ', text)
    return [line.strip() for line in joined.splitlines() if re.search(r'\bgit\b.*\bpush\b', line)]


class EveryWorkflow(unittest.TestCase):
    def test_actions_are_pinned_to_full_shas_with_a_version_comment(self):
        for path in glob.glob(os.path.join(WORKFLOWS, '*.yml')):
            with open(path, encoding='utf-8') as f:
                for line in f:
                    if 'uses:' in line:
                        with self.subTest(os.path.basename(path), line=line.strip()):
                            self.assertRegex(line, r'uses: [\w.-]+/[\w./-]+@[0-9a-f]{40} # \S')

    def test_each_has_a_top_level_permissions_block(self):
        for path in glob.glob(os.path.join(WORKFLOWS, '*.yml')):
            with self.subTest(os.path.basename(path)), open(path, encoding='utf-8') as f:
                self.assertRegex(f.read(), r'(?m)^permissions:')

    def test_one_checkout_sha_everywhere(self):
        shas = set()
        for path in glob.glob(os.path.join(WORKFLOWS, '*.yml')):
            with open(path, encoding='utf-8') as f:
                shas.update(re.findall(r'actions/checkout@([0-9a-f]{40})', f.read()))
        self.assertEqual(len(shas), 1, shas)


class Bots(unittest.TestCase):
    def test_bots_run_on_ubuntu_by_schedule_and_by_hand_within_five_minutes(self):
        for name in BOTS:
            with self.subTest(name):
                text = _workflow(name)
                self.assertRegex(text, r'(?m)^  workflow_dispatch:')
                self.assertRegex(text, r'(?m)^  schedule:')
                runs_on = re.findall(r'runs-on: (\S+)', text)
                self.assertTrue(runs_on)
                self.assertEqual(set(runs_on), {'ubuntu-latest'})
                timeouts = [int(t) for t in re.findall(r'timeout-minutes: (\d+)', text)]
                self.assertEqual(len(timeouts), len(runs_on), 'every job sets timeout-minutes')
                self.assertTrue(all(t <= 5 for t in timeouts), timeouts)

    def test_bots_never_push_to_main(self):
        for name in BOTS:
            with self.subTest(name):
                pushes = _pushes(_workflow(name))
                self.assertTrue(pushes)
                for p in pushes:
                    self.assertNotRegex(p, r'\bmain\b|\bmaster\b')

    def test_checkout_does_not_keep_credentials(self):
        for name in BOTS:
            with self.subTest(name):
                text = _workflow(name)
                self.assertEqual(text.count('actions/checkout@'), text.count('persist-credentials: false'))


class PaperData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = _workflow('paper-data.yml')

    def test_daily_at_0330_utc(self):
        self.assertIn("- cron: '30 3 * * *'", self.text)

    def test_may_write_contents_and_nothing_else(self):
        perms = re.search(r'(?m)^permissions:\n((?:  .*\n)+)', self.text).group(1)
        self.assertEqual(perms.split(), ['contents:', 'write'])

    def test_replays_all_three_trials_with_the_vendored_engines(self):
        self.assertIn('vendor/velez_research/realdata/paper.py fetch', self.text)
        self.assertIn('vendor/velez_research/realdata/paper.py run', self.text)
        self.assertIn('vendor/velez_research/carry/paper_carry.py run', self.text)
        self.assertIn('vendor/velez_research/requirements.txt', self.text)

    def test_commits_runs_to_the_data_branch_only(self):
        for p in _pushes(self.text):
            self.assertRegex(p, r'HEAD:refs/heads/data$')
        self.assertIn('--orphan data', self.text)
        self.assertIn('runs/forward_', self.text)

    def test_runs_one_at_a_time(self):
        self.assertRegex(self.text, r'(?m)^concurrency:')


class FixtureRefresh(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = _workflow('fixture-refresh.yml')

    def test_monthly_on_the_second(self):
        self.assertRegex(self.text, r"- cron: '\d+ \d+ 2 \* \*'")

    def test_permissions_are_contents_and_pull_requests_write(self):
        perms = re.search(r'(?m)^permissions:\n((?:  .*\n)+)', self.text).group(1)
        self.assertEqual(sorted(perms.split()), sorted(['contents:', 'write', 'pull-requests:', 'write']))

    def test_records_to_the_end_of_last_month_then_rebuilds_golden(self):
        self.assertIn('python -I tools/fixtures.py record --cutoff', self.text)
        self.assertIn('python -I tools/fixtures.py golden', self.text)
        self.assertLess(self.text.index('fixtures.py record'), self.text.index('fixtures.py golden'))
        self.assertIn('-01) -1 day', self.text)

    def test_pushes_a_bot_branch_and_opens_a_pull_request_into_main(self):
        for p in _pushes(self.text):
            self.assertRegex(p, r'refs/heads/bot/fixture-refresh$')
        self.assertIn('gh api', self.text)
        self.assertIn('/pulls', self.text)
        self.assertIn('base=main', self.text)


class UpliftAudit(unittest.TestCase):
    def test_weekly_and_uploads_the_report(self):
        text = _workflow('uplift.yml')
        self.assertRegex(text, r"- cron: '\d+ \d+ \* \* \d'")
        self.assertIn('workflow_dispatch:', text)
        self.assertIn('actions/upload-artifact@', text)
        self.assertIn('name: agentic-uplift-report', text)


class Dependabot(unittest.TestCase):
    def test_weekly_pip_npm_and_actions(self):
        text = _read('.github', 'dependabot.yml')
        self.assertRegex(text, r'(?m)^version: 2$')
        entries = re.findall(r'package-ecosystem: "?([\w-]+)"?\s+directory: "?([^"\s]+)"?\s+schedule:\s+interval: "?(\w+)', text)
        self.assertEqual(sorted(entries), [('github-actions', '/', 'weekly'), ('npm', '/client', 'weekly'),
                                           ('pip', '/server', 'weekly')])


if __name__ == '__main__':
    unittest.main()
