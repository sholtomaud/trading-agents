"""python -m trading_agents.lab: run the rooms for a few generations without the server (e2e snapshots)."""
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout

from trading_agents import config
from trading_agents.lab import __main__ as cli
from trading_agents.lab.agents import AgentStore

INI = """[data]
dir = {d}
market = fixtures
[lab]
enabled = true
rooms = 1
agents_per_room = 2
seed = 4
room_families = velez_gate
symbols = BTCUSDT
train_start = 2026-04-01
validation_start = 2026-08-01
test_start = 2026-10-01
test_end = 2026-12-01
history_days = 31
children = 2
"""


class Cli(unittest.TestCase):
    def test_runs_generations_and_reset_starts_over(self):
        with tempfile.TemporaryDirectory() as d:
            ini = os.path.join(d, 'lab.ini')
            with open(ini, 'w') as f:
                f.write(INI.format(d=d))
            out = io.StringIO()
            with redirect_stdout(out):
                cli.main(['--config', ini, '--generations', '2', '--now', '2026-12-16T09:00:00Z'])
            self.assertIn('2 agents', out.getvalue())
            path = config.load(ini).lab_db
            store = AgentStore(path)
            agents = store.agents()
            self.assertEqual([a.generation >= 2 for a in agents], [True, True])
            self.assertTrue(all(a.created_at == '2026-12-16T09:00:00Z' for a in agents))
            store.close()
            with redirect_stdout(io.StringIO()):
                cli.main(['--config', ini, '--generations', '1', '--reset', '--now', '2026-12-16T09:00:00Z'])
            store = AgentStore(path)
            self.assertEqual([a.generation for a in store.agents()], [1, 1])
            store.close()

    def test_queue_next_leaves_the_next_generation_queued(self):
        with tempfile.TemporaryDirectory() as d:
            ini = os.path.join(d, 'lab.ini')
            with open(ini, 'w') as f:
                f.write(INI.format(d=d))
            with redirect_stdout(io.StringIO()):
                cli.main(['--config', ini, '--generations', '1', '--queue-next', '--now', '2026-12-16T09:00:00Z'])
            store = AgentStore(config.load(ini).lab_db)
            agents = store.agents()
            self.assertEqual([(a.state, a.generation) for a in agents], [('searching', 1), ('searching', 1)])
            self.assertTrue(all(a.job_id is not None for a in agents))
            store.close()

    def test_needs_the_lab_enabled(self):
        with tempfile.TemporaryDirectory() as d:
            ini = os.path.join(d, 'lab.ini')
            with open(ini, 'w') as f:
                f.write(INI.format(d=d).replace('enabled = true', 'enabled = false'))
            with self.assertRaises(SystemExit):
                cli.main(['--config', ini, '--generations', '1'])


if __name__ == '__main__':
    unittest.main()
