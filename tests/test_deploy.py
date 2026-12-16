"""Running the app on a Mac: the launchd agent, the deployment settings and the Make targets.

    python -m unittest discover -s tests

Standard library only and offline, like the golden replay. Apple's `container` and launchctl
cannot run in CI, so these check what can be checked anywhere: the rendered plist, the .ini the
container reads, and the shape of the Make targets.
"""
import configparser, os, plistlib, re, shutil, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
sys.path.insert(0, os.path.join(ROOT, 'server'))
import launch_agent  # noqa: E402
from trading_agents import config  # noqa: E402

TEMPLATE = os.path.join(ROOT, 'deploy', 'com.trading-agents.plist')
MAC_INI = os.path.join(ROOT, 'deploy', 'config.mac.ini')


def _template():
    with open(TEMPLATE, encoding='utf-8') as f:
        return f.read()


class LaunchAgent(unittest.TestCase):
    repo = '/Users/ada/src/trading-agents'
    home = '/Users/ada'

    def render(self, **kw):
        args = dict(repo=self.repo, home=self.home)
        args.update(kw)
        return plistlib.loads(launch_agent.render(_template(), **args).encode('utf-8'))

    def test_runs_make_up_in_the_repo_at_login(self):
        p = self.render()
        self.assertEqual(p['Label'], 'com.trading-agents')
        self.assertEqual(p['ProgramArguments'], ['/usr/bin/make', '-C', self.repo, 'up'])
        self.assertEqual(p['WorkingDirectory'], self.repo)
        self.assertIs(p['RunAtLoad'], True)
        # `make up` starts the container detached and exits; launchd must not respawn it.
        self.assertFalse(p.get('KeepAlive', False))

    def test_make_can_be_overridden(self):
        self.assertEqual(self.render(make='/opt/homebrew/bin/gmake')['ProgramArguments'][0], '/opt/homebrew/bin/gmake')

    def test_logs_go_to_the_users_library(self):
        p = self.render()
        logs = os.path.join(self.home, 'Library', 'Logs', 'trading-agents')
        self.assertEqual(os.path.dirname(p['StandardOutPath']), logs)
        self.assertEqual(os.path.dirname(p['StandardErrorPath']), logs)

    def test_path_finds_container_and_homebrew(self):
        # launchd starts agents with PATH=/usr/bin:/bin:/usr/sbin:/sbin; `container` is in /usr/local/bin.
        path = self.render()['EnvironmentVariables']['PATH'].split(':')
        for d in ('/usr/local/bin', '/opt/homebrew/bin', '/usr/bin', '/bin'):
            self.assertIn(d, path)

    def test_paths_with_xml_characters_round_trip(self):
        repo = '/Users/ada/A & B <work>/trading-agents'
        p = self.render(repo=repo)
        self.assertEqual(p['ProgramArguments'][2], repo)
        self.assertEqual(p['WorkingDirectory'], repo)

    def test_every_placeholder_is_filled(self):
        text = launch_agent.render(_template(), repo=self.repo, home=self.home)
        self.assertNotRegex(text, r'@[A-Z_]+@')

    def test_relative_paths_are_refused(self):
        with self.assertRaises(ValueError):
            launch_agent.render(_template(), repo='trading-agents', home=self.home)
        with self.assertRaises(ValueError):
            launch_agent.render(_template(), repo=self.repo, home='ada')

    def test_command_line_writes_the_agent(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, 'LaunchAgents', 'com.trading-agents.plist')
            launch_agent.main(['--repo', self.repo, '--home', self.home, '--out', out])
            with open(out, 'rb') as f:
                self.assertEqual(plistlib.load(f)['ProgramArguments'][2], self.repo)


class MacSettings(unittest.TestCase):
    """deploy/config.mac.ini is copied to server/config.ini and mounted into the runtime image."""

    def ini(self):
        cp = configparser.ConfigParser()
        with open(MAC_INI, encoding='utf-8') as f:
            cp.read_file(f)
        return cp

    def test_replays_the_archive_into_the_store_with_live_prices(self):
        s = config.load(MAC_INI)
        self.assertEqual((s.data_mode, s.market, s.feed), ('store', 'archive', 'binance'))

    def test_binds_to_localhost_by_default(self):
        # The container is started with --host 0.0.0.0; the file stays safe if run outside one.
        self.assertEqual(self.ini().get('server', 'host'), '127.0.0.1')

    def test_paths_resolve_to_the_host_bind_mount_from_server_config_ini(self):
        # Copied to <repo>/server/config.ini (and mounted at /app/server/config.ini), the data dir is
        # <repo>/var (mounted at /app/var) and the client is the image's /app/client/dist.
        with tempfile.TemporaryDirectory() as repo:
            os.makedirs(os.path.join(repo, 'server'))
            dest = os.path.join(repo, 'server', 'config.ini')
            shutil.copyfile(MAC_INI, dest)
            s = config.load(dest)
        self.assertEqual(s.data_dir, os.path.join(repo, 'var'))
        self.assertEqual(s.static_dir, os.path.join(repo, 'client', 'dist'))

    def test_has_no_secrets(self):
        with open(MAC_INI, encoding='utf-8') as f:
            text = f.read().lower()
        for word in ('api_key', 'secret', 'password', 'token'):
            self.assertNotIn(word + ' =', text)


class MakeTargets(unittest.TestCase):
    targets = ('up', 'down', 'logs', 'status', 'install-agent', 'uninstall-agent')

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, 'Makefile'), encoding='utf-8') as f:
            cls.text = f.read()

    def recipe(self, target):
        m = re.search(rf'^{re.escape(target)}:[^\n]*\n((?:\t[^\n]*\n|[^\S\n]*\n)*)', self.text, re.M)
        self.assertIsNotNone(m, target)
        return m.group(1)

    def test_each_target_has_its_own_phony_line_and_help(self):
        for t in self.targets:
            with self.subTest(t):
                self.assertEqual(len(re.findall(rf'^\.PHONY: {re.escape(t)}$', self.text, re.M)), 1)
                self.assertRegex(self.text, rf'(?m)^{re.escape(t)}:.*## \S')

    def test_up_is_no_longer_a_stub(self):
        self.assertNotIn('not built yet', self.text)

    def test_up_publishes_on_localhost_only(self):
        up = self.recipe('up')
        self.assertRegex(up, r'-p 127\.0\.0\.1:\$\(PORT\):8000')
        self.assertNotRegex(up, r'-p \$\(PORT\)')

    def test_up_keeps_data_and_settings_on_the_host(self):
        up = self.recipe('up')
        self.assertIn(':/app/var', up)
        self.assertIn(':/app/server/config.ini:ro', up)
        self.assertIn('TRADING_AGENTS_CONFIG=/app/server/config.ini', up)

    def test_up_runs_detached_under_a_name(self):
        up = self.recipe('up')
        self.assertRegex(up, r'run -d\b')
        self.assertIn('--name $(APP)', up)

    def test_up_starts_apple_container_services_first(self):
        self.assertIn('system start', self.recipe('up'))

    def test_install_agent_uses_launchctl_bootstrap(self):
        self.assertIn('launch_agent.py', self.recipe('install-agent'))
        self.assertIn('launchctl bootstrap gui/', self.recipe('install-agent'))
        self.assertIn('launchctl bootout gui/', self.recipe('uninstall-agent'))


if __name__ == '__main__':
    unittest.main()
