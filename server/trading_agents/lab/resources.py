"""How much of the machine is free: CPU and memory headroom, and whether it runs on battery.

No psutil. On Linux the sampler reads

- `/proc/loadavg` (1-minute load) and `/proc/meminfo` (MemTotal, MemAvailable);
- cgroup v2 limits, when there are any: `/sys/fs/cgroup/cpu.max` (quota/period CPUs),
  `memory.max` and `memory.current`;
- pressure stall information (PSI): `/sys/fs/cgroup/{cpu,memory}.pressure`, else
  `/proc/pressure/{cpu,memory}`. The `some avg10` share is the fraction of the last 10 seconds in
  which some task waited for CPU or memory.

On macOS it uses `os.getloadavg()`, `sysctl -n hw.memsize` and `vm_stat` (free + inactive +
speculative pages count as available).

Headroom is a fraction in [0, 1]:

- CPU: `min(1 - load1 / cores, 1 - cpu_pressure)`, where `cores` is every core the kernel shows.
  Load average is machine-wide, so it is compared with every core, not with a cgroup quota; the
  quota only caps how many workers the pool may run (`cpus`).
- Memory: the smallest of `MemAvailable / MemTotal`, `1 - memory.current / memory.max` (when the
  cgroup is limited) and `1 - memory_pressure`. If nothing can be read the reading is 1.0 (unknown
  must not stall the pool; the CPU reading still protects the machine).

**In a container.** Inside Apple's `container` each container runs in its own lightweight VM, so
everything here measures that VM, not the Mac. The VM's CPU and memory limits are therefore what
protect the laptop's other apps: start the app with explicit limits, for example
`container run --cpus 6 --memory 8g ...` on a 10-core, 16 GB Mac (cores minus two or more, and
about half the RAM), and the pool sizes itself inside them. With Docker on Linux the load average
and /proc/meminfo are the host's, and the cgroup files carry the container's limits; give the
container `--cpus` and `--memory` the same way.

Every reader takes an injectable root path, command runner and platform so tests use fake files.
"""
from __future__ import annotations

import glob
import os
import subprocess
import sys
from dataclasses import asdict, dataclass
from typing import Callable

Runner = Callable[[list[str]], str]


def run_command(argv: list[str]) -> str:
    return subprocess.run(argv, check=True, capture_output=True, text=True, timeout=10).stdout


@dataclass(frozen=True)
class Load:
    """One reading of the machine (or the container's VM, or its cgroup)."""
    source: str                    # 'linux' | 'cgroup' | 'macos'
    cpus: float                    # CPUs the pool may use: cores, or the cgroup quota if lower
    load1: float | None            # 1-minute load average
    cpu_headroom: float            # [0, 1]
    mem_total: int | None          # bytes the pool may use
    mem_available: int | None      # bytes
    mem_headroom: float            # [0, 1]
    cpu_pressure: float | None     # PSI some avg10 as a fraction
    mem_pressure: float | None

    def as_dict(self) -> dict:
        return asdict(self)


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def _psi_some_avg10(text: str) -> float | None:
    for line in text.splitlines():
        parts = line.split()
        if parts and parts[0] == 'some':
            for p in parts[1:]:
                if p.startswith('avg10='):
                    return float(p[6:]) / 100.0
    return None


class Sampler:
    """`sample()` returns a `Load`. Inject `root`, `platform`, `cpu_count`, `run` and `loadavg` in tests."""

    def __init__(self, root: str = '/', platform: str = sys.platform, cpu_count: int | None = None,
                 run: Runner = run_command, loadavg: Callable[[], tuple[float, float, float]] | None = None):
        self.root = root
        self.platform = platform
        self.cores = cpu_count if cpu_count is not None else (os.cpu_count() or 1)
        self.cores = max(1, self.cores)
        self.run = run
        self.loadavg = loadavg or os.getloadavg

    def _read(self, path: str) -> str | None:
        try:
            with open(os.path.join(self.root, path.lstrip('/')), encoding='ascii') as f:
                return f.read()
        except (OSError, UnicodeDecodeError):
            return None

    def sample(self) -> Load:
        return self._macos() if self.platform == 'darwin' else self._linux()

    # -- Linux -------------------------------------------------------------------------------

    def _linux(self) -> Load:
        source = 'linux'
        load1 = None
        text = self._read('/proc/loadavg')
        if text:
            try:
                load1 = float(text.split()[0])
            except (ValueError, IndexError):
                load1 = None
        cpus: float = float(self.cores)
        cpu_max = self._read('/sys/fs/cgroup/cpu.max')
        if cpu_max:
            parts = cpu_max.split()
            if len(parts) == 2 and parts[0] != 'max':
                try:
                    quota = int(parts[0]) / int(parts[1])
                    if quota < cpus:
                        cpus, source = quota, 'cgroup'
                except (ValueError, ZeroDivisionError):
                    pass

        mem_total = mem_available = None
        heads: list[float] = []
        info = self._read('/proc/meminfo')
        if info:
            fields = {}
            for line in info.splitlines():
                name, _, rest = line.partition(':')
                try:
                    fields[name.strip()] = int(rest.split()[0]) * 1024
                except (ValueError, IndexError):
                    pass
            if fields.get('MemTotal') and 'MemAvailable' in fields:
                mem_total, mem_available = fields['MemTotal'], fields['MemAvailable']
                heads.append(mem_available / mem_total)
        mmax, mcur = self._read('/sys/fs/cgroup/memory.max'), self._read('/sys/fs/cgroup/memory.current')
        if mmax and mcur and mmax.strip() != 'max':
            try:
                limit, used = int(mmax), int(mcur)
                if limit > 0 and (mem_total is None or limit < mem_total):
                    mem_total, mem_available, source = limit, max(0, limit - used), 'cgroup'
                heads.append(1 - used / limit)
            except ValueError:
                pass

        cpu_p = mem_p = None
        for kind in ('cpu', 'memory'):
            text = self._read(f'/sys/fs/cgroup/{kind}.pressure') or self._read(f'/proc/pressure/{kind}')
            value = _psi_some_avg10(text) if text else None
            if kind == 'cpu':
                cpu_p = value
            else:
                mem_p = value
        cpu_heads = [] if load1 is None else [1 - load1 / self.cores]
        if cpu_p is not None:
            cpu_heads.append(1 - cpu_p)
        if mem_p is not None:
            heads.append(1 - mem_p)
        return Load(source=source, cpus=cpus, load1=load1,
                    cpu_headroom=_clamp(min(cpu_heads)) if cpu_heads else 1.0,
                    mem_total=mem_total, mem_available=mem_available,
                    mem_headroom=_clamp(min(heads)) if heads else 1.0,
                    cpu_pressure=cpu_p, mem_pressure=mem_p)

    # -- macOS -------------------------------------------------------------------------------

    def _macos(self) -> Load:
        try:
            load1: float | None = float(self.loadavg()[0])
        except OSError:
            load1 = None
        mem_total = mem_available = None
        try:
            mem_total = int(self.run(['sysctl', '-n', 'hw.memsize']).strip())
            page, pages = 4096, {}
            for line in self.run(['vm_stat']).splitlines():
                if 'page size of' in line:
                    page = int(line.split('page size of')[1].split()[0])
                    continue
                name, _, rest = line.partition(':')
                try:
                    pages[name.strip()] = int(rest.strip().rstrip('.'))
                except ValueError:
                    pass
            free = sum(pages.get(k, 0) for k in ('Pages free', 'Pages inactive', 'Pages speculative'))
            mem_available = free * page
        except (OSError, ValueError, subprocess.SubprocessError):
            mem_total = mem_available = None
        return Load(source='macos', cpus=float(self.cores), load1=load1,
                    cpu_headroom=_clamp(1 - load1 / self.cores) if load1 is not None else 1.0,
                    mem_total=mem_total, mem_available=mem_available,
                    mem_headroom=_clamp(mem_available / mem_total) if mem_total and mem_available is not None else 1.0,
                    cpu_pressure=None, mem_pressure=None)


def power_source(root: str = '/', platform: str = sys.platform, run: Runner = run_command) -> str:
    """'mains', 'battery' or 'unknown'.

    Linux: a `Mains` supply under /sys/class/power_supply that is online means mains; mains supplies
    all offline means battery. macOS: `pmset -g batt`. Inside a container neither is visible, so the
    answer is 'unknown', which the pool treats as mains: pause-on-battery then only works when the
    server runs on the Mac itself.
    """
    if platform == 'darwin':
        try:
            out = run(['pmset', '-g', 'batt'])
        except (OSError, subprocess.SubprocessError):
            return 'unknown'
        if "'Battery Power'" in out:
            return 'battery'
        if "'AC Power'" in out:
            return 'mains'
        return 'unknown'
    mains = []
    for d in sorted(glob.glob(os.path.join(root, 'sys/class/power_supply/*'))):
        try:
            with open(os.path.join(d, 'type'), encoding='ascii') as f:
                if f.read().strip() != 'Mains':
                    continue
            with open(os.path.join(d, 'online'), encoding='ascii') as f:
                mains.append(f.read().strip() == '1')
        except OSError:
            continue
    if not mains:
        return 'unknown'
    return 'mains' if any(mains) else 'battery'
