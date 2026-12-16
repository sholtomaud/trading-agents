"""Work package 1: the committed contract matches the models, and lists the stream messages."""
import json
import os
import sys
import unittest

from tests.helpers import ROOT

sys.path.insert(0, os.path.join(ROOT, 'tools'))
import contract as tool  # noqa: E402

STREAM = ['SnapshotMessage', 'MarkMessage', 'TradeMessage', 'TrialMessage', 'EventMessage', 'PriceMessage',
          'StatusMessage', 'HeartbeatMessage']


class Contract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = tool.build()

    def test_committed_files_are_fresh(self):
        for name, text in self.files.items():
            with self.subTest(name):
                path = os.path.join(ROOT, 'contract', name)
                with open(path, encoding='utf-8') as f:
                    self.assertEqual(f.read(), text, f'contract/{name} is stale: run python tools/contract.py')

    def test_stream_messages_are_openapi_components(self):
        schemas = json.loads(self.files['openapi.json'])['components']['schemas']
        for name in STREAM + ['StreamMessage', 'Trial', 'Event', 'Status', 'Trade']:
            self.assertIn(name, schemas)
        self.assertEqual(len(schemas['StreamMessage']['oneOf']), len(STREAM))

    def test_asyncapi_lists_every_message_type(self):
        doc = json.loads(self.files['asyncapi.json'])
        self.assertEqual(set(doc['channels']['stream']['messages']),
                         {'snapshot', 'mark', 'trade', 'trial', 'event', 'price', 'status', 'heartbeat'})

    def test_types_cover_the_stream(self):
        ts = self.files['types.ts']
        for name in STREAM + ['Trial', 'TrialSummary', 'Event', 'Status', 'Trade', 'StreamMessage']:
            self.assertRegex(ts, rf'export (interface|type) {name}\b')
        self.assertIn('type: "snapshot";', ts)
        self.assertIn('equity: [string, number][];', ts)


class TypeGenerator(unittest.TestCase):
    def test_schema_shapes(self):
        cases = [
            ({'type': 'string'}, 'string'),
            ({'type': 'integer'}, 'number'),
            ({'anyOf': [{'type': 'string'}, {'type': 'null'}]}, 'string | null'),
            ({'enum': ['a', 'b']}, '"a" | "b"'),
            ({'const': 0}, '0'),
            ({'type': 'array', 'items': {'$ref': '#/components/schemas/Trade'}}, 'Trade[]'),
            ({'type': 'array', 'items': {'anyOf': [{'type': 'string'}, {'type': 'integer'}]}}, '(string | number)[]'),
            ({'type': 'array', 'prefixItems': [{'type': 'string'}, {'type': 'number'}]}, '[string, number]'),
            ({'type': 'object', 'additionalProperties': {'type': 'number'}}, 'Record<string, number>'),
        ]
        for schema, want in cases:
            with self.subTest(want):
                self.assertEqual(tool.ts_type(schema), want)


if __name__ == '__main__':
    unittest.main()
