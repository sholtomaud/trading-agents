"""Work package 8: the load sampler reads CPU and memory headroom from /proc, cgroup v2 and PSI on
Linux, and from os.getloadavg, sysctl and vm_stat on macOS, without psutil. Tests use fake files
and a fake command runner."""
import os
import tempfile
import unittest

from trading_agents.lab import resources as R

MEMINFO = """MemTotal:       16000000 kB
MemFree:         2000000 kB
MemAvailable:    8000000 kB
Buffers:          100000 kB
"""
PSI = """some avg10=12.50 avg60=3.00 avg300=1.00 total=123
full avg10=1.00 avg60=0.50 avg300=0.10 total=45
"""
VM_STAT = """Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                               100000.
Pages active:                             300000.
Pages inactive:                           150000.
Pages speculative:                         50000.
Pages throttled:                               0.
Pages wired down:                         200000.
"""


def write(root, rel, text):
    path = os.path.join(root, rel.lstrip('/'))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)


class LinuxSampler(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        write(self.root, '/proc/loadavg', '2.00 1.50 1.00 3/400 12345\n')
        write(self.root, '/proc/meminfo', MEMINFO)

    def tearDown(self):
        self.tmp.cleanup()

    def sampler(self, cpus=8):
        return R.Sampler(root=self.root, platform='linux', cpu_count=cpus)

    def test_proc_only(self):
        s = self.sampler().sample()
        self.assertEqual(s.source, 'linux')
        self.assertEqual(s.cpus, 8)
        self.assertAlmostEqual(s.load1, 2.0)
        self.assertAlmostEqual(s.cpu_headroom, 0.75)
        self.assertEqual(s.mem_total, 16_000_000 * 1024)
        self.assertEqual(s.mem_available, 8_000_000 * 1024)
        self.assertAlmostEqual(s.mem_headroom, 0.5)
        self.assertIsNone(s.cpu_pressure)
        self.assertIsNone(s.mem_pressure)

    def test_load_above_cores_is_zero_headroom(self):
        write(self.root, '/proc/loadavg', '20.0 1 1 1/1 1\n')
        self.assertEqual(self.sampler().sample().cpu_headroom, 0.0)

    def test_cgroup_limits_win_when_tighter(self):
        write(self.root, '/sys/fs/cgroup/cpu.max', '200000 100000\n')
        write(self.root, '/sys/fs/cgroup/memory.max', str(4 * 1024 ** 3) + '\n')
        write(self.root, '/sys/fs/cgroup/memory.current', str(3 * 1024 ** 3) + '\n')
        s = self.sampler().sample()
        self.assertEqual(s.source, 'cgroup')
        self.assertAlmostEqual(s.cpus, 2.0)
        self.assertEqual(s.mem_total, 4 * 1024 ** 3)
        self.assertEqual(s.mem_available, 1 * 1024 ** 3)
        self.assertAlmostEqual(s.mem_headroom, 0.25)

    def test_unlimited_cgroup_falls_back_to_the_machine(self):
        write(self.root, '/sys/fs/cgroup/cpu.max', 'max 100000\n')
        write(self.root, '/sys/fs/cgroup/memory.max', 'max\n')
        write(self.root, '/sys/fs/cgroup/memory.current', '1000\n')
        s = self.sampler().sample()
        self.assertEqual(s.cpus, 8)
        self.assertEqual(s.mem_total, 16_000_000 * 1024)
        self.assertAlmostEqual(s.mem_headroom, 0.5)

    def test_pressure_lowers_headroom(self):
        write(self.root, '/sys/fs/cgroup/cpu.pressure', PSI)
        write(self.root, '/sys/fs/cgroup/memory.pressure', PSI.replace('12.50', '60.00'))
        s = self.sampler().sample()
        self.assertAlmostEqual(s.cpu_pressure, 0.125)
        self.assertAlmostEqual(s.mem_pressure, 0.6)
        self.assertAlmostEqual(s.cpu_headroom, 0.75)   # load headroom 0.75 < 1 - 0.125
        self.assertAlmostEqual(s.mem_headroom, 0.4)    # 1 - 0.6 < 0.5

    def test_pressure_falls_back_to_proc(self):
        write(self.root, '/proc/pressure/cpu', PSI.replace('12.50', '50.00'))
        s = self.sampler().sample()
        self.assertAlmostEqual(s.cpu_pressure, 0.5)
        self.assertAlmostEqual(s.cpu_headroom, 0.5)

    def test_cpu_count_is_never_zero(self):
        self.assertEqual(R.Sampler(root=self.root, platform='linux', cpu_count=None).sample().cpus >= 1, True)


class MacSampler(unittest.TestCase):
    def test_sysctl_and_vm_stat(self):
        calls = []

        def run(argv):
            calls.append(argv)
            if argv[0] == 'sysctl':
                return str(16 * 1024 ** 3) + '\n'
            if argv[0] == 'vm_stat':
                return VM_STAT
            raise AssertionError(argv)

        s = R.Sampler(platform='darwin', cpu_count=10, run=run, loadavg=lambda: (5.0, 1.0, 1.0)).sample()
        self.assertEqual(s.source, 'macos')
        self.assertAlmostEqual(s.cpu_headroom, 0.5)
        self.assertEqual(s.mem_total, 16 * 1024 ** 3)
        self.assertEqual(s.mem_available, (100000 + 150000 + 50000) * 16384)
        self.assertAlmostEqual(s.mem_headroom, 300000 * 16384 / (16 * 1024 ** 3))
        self.assertEqual([c[0] for c in calls], ['sysctl', 'vm_stat'])

    def test_unreadable_memory_means_no_memory_headroom_reading(self):
        def run(argv):
            raise OSError('no such command')

        s = R.Sampler(platform='darwin', cpu_count=4, run=run, loadavg=lambda: (1.0, 1.0, 1.0)).sample()
        self.assertIsNone(s.mem_total)
        self.assertEqual(s.mem_headroom, 1.0)  # unknown: do not block the pool on a missing tool


class Power(unittest.TestCase):
    def test_linux_mains(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, '/sys/class/power_supply/AC/type', 'Mains\n')
            write(root, '/sys/class/power_supply/AC/online', '1\n')
            write(root, '/sys/class/power_supply/BAT0/type', 'Battery\n')
            self.assertEqual(R.power_source(root=root, platform='linux'), 'mains')
            write(root, '/sys/class/power_supply/AC/online', '0\n')
            self.assertEqual(R.power_source(root=root, platform='linux'), 'battery')

    def test_linux_without_supplies_is_unknown(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(R.power_source(root=root, platform='linux'), 'unknown')

    def test_macos_pmset(self):
        for text, want in (("Now drawing from 'Battery Power'\n -InternalBattery-0 80%;", 'battery'),
                           ("Now drawing from 'AC Power'\n -InternalBattery-0 100%;", 'mains')):
            with self.subTest(want):
                self.assertEqual(R.power_source(platform='darwin', run=lambda argv, t=text: t), want)

    def test_macos_pmset_failure_is_unknown(self):
        def run(argv):
            raise OSError('nope')
        self.assertEqual(R.power_source(platform='darwin', run=run), 'unknown')


if __name__ == '__main__':
    unittest.main()
