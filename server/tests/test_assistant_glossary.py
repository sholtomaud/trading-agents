"""The assistant's glossary tool returns the whole glossary, however many entries it grows to."""

import json
import unittest

from fastapi.testclient import TestClient

from trading_agents.assistant import tools as TL
from tests.test_assistant_tools import Base


class WholeGlossary(Base):
    def test_every_entry_comes_back_uncut(self):
        rest = TestClient(self.app).get('/api/glossary').json()
        self.assertGreater(len(rest), TL.MAX_ITEMS, 'the glossary outgrew the generic list cut')
        got = json.loads(self.call('get_glossary').text)
        self.assertIsInstance(got, list, 'no {"data", "truncated"} wrapper')
        self.assertEqual([g['key'] for g in got], [g['key'] for g in rest])

    def test_other_lists_are_still_cut(self):
        out, notes = TL.shrink({'rows': list(range(300))})
        self.assertEqual(len(out['rows']), TL.MAX_ITEMS)
        self.assertTrue(notes)

    def test_a_tool_can_raise_its_own_list_limit(self):
        out, notes = TL.shrink({'rows': list(range(300))}, max_items=500)
        self.assertEqual(len(out['rows']), 300)
        self.assertEqual(notes, [])


if __name__ == '__main__':
    unittest.main()
