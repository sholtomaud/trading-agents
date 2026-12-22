"""Every end-to-end config still starts, and with the assistant off (no [assistant] section) it answers
in words: GET /api/assistant says why, POST /api/assistant is a 200 reply with stop='error', and GET
/api/tools lists the tools. The data directory is a temporary one so the e2e state is left alone."""
import dataclasses
import glob
import os
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient

from trading_agents import config
from trading_agents.__main__ import build
from trading_agents.assistant import tools as TL
from trading_agents.assistant.service import DISABLED_REASON
from trading_agents.lab import work
from trading_agents.models import AssistantReply, AssistantStatus

E2E = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'client', 'e2e')


class E2EConfigs(unittest.TestCase):
    def test_each_config_starts_with_the_assistant_off(self):
        inis = sorted(glob.glob(os.path.join(E2E, '*.ini')))
        self.assertTrue(inis)
        for ini in inis:
            with self.subTest(os.path.basename(ini)):
                d = tempfile.mkdtemp(prefix='ta-e2e-assist-')
                self.addCleanup(shutil.rmtree, d, True)
                work.clear_cache()
                s = config.load(ini)
                self.assertFalse(s.assistant.enabled)
                s = dataclasses.replace(s, data_dir=d, static_dir=None)
                c = TestClient(build(s))
                st = AssistantStatus.model_validate(c.get('/api/assistant').json())
                self.assertEqual((st.enabled, st.reason), (False, DISABLED_REASON))
                r = c.post('/api/assistant', json={'question': 'What does this page tell me?'})
                self.assertEqual(r.status_code, 200, r.text)
                rep = AssistantReply.model_validate(r.json())
                self.assertEqual((rep.stop, rep.text), ('error', DISABLED_REASON))
                self.assertEqual([t['name'] for t in c.get('/api/tools').json()], [t['name'] for t in TL.specs()])
        work.clear_cache()


if __name__ == '__main__':
    unittest.main()
