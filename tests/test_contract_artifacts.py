import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from contract_artifacts import UnsupportedArtifact, inventory, postgres_ddl


def fixture():
    account = {'name': 'account', 'physicalType': 'integer', 'primaryKey': True, 'primaryKeyPosition': 1}
    number = {'name': 'number', 'physicalType': 'integer', 'primaryKey': True, 'primaryKeyPosition': 2}
    return {'id': 'example', 'schema': [
        {'id': 'parents', 'name': 'parent', 'physicalType': 'table', 'properties': [number, account]},
        {'name': 'child', 'physicalName': 'child data', 'physicalType': 'table',
         'properties': [{'name': 'account', 'physicalType': 'integer'},
                        {'name': 'number', 'physicalType': 'integer'},
                        {'name': 'amount', 'physicalType': 'decimal(12,2)'},
                        {'name': 'event', 'physicalType': 'text', 'unique': True}],
         'quality': [{'name': 'business intent', 'type': 'text'}],
         'relationships': [{'from': ['child.account', 'child.number'],
                            'to': ['parent.account', 'parent.number']}]},
    ]}


class ContractArtifactsTests(unittest.TestCase):
    def test_composite_relationship_and_nullable_decimal(self):
        document = fixture()
        ddl = postgres_ddl(document)
        self.assertEqual(ddl, postgres_ddl(document))
        self.assertIn('PRIMARY KEY ("account", "number")', ddl)
        self.assertIn('"amount" decimal(12,2),', ddl)
        self.assertIn('"event" text UNIQUE', ddl)
        self.assertIn('ALTER TABLE "child data" ADD FOREIGN KEY ("account", "number") '
                      'REFERENCES "parent" ("account", "number");', ddl)
        self.assertEqual(inventory(document)['objects'][0]['id'], 'parents')
        self.assertEqual(inventory(document)['objects'][1]['rules'], {'business intent': 'text'})

    def test_declines_executable_rules_and_new_structural_fields(self):
        document = fixture()
        document['schema'][1]['quality'][0]['type'] = 'sql'
        with self.assertRaisesRegex(UnsupportedArtifact, 'Executable ODCS quality rules'):
            postgres_ddl(document)
        document = fixture()
        document['schema'][1]['context'] = {}
        with self.assertRaisesRegex(UnsupportedArtifact, 'Unsupported schema or column fields'):
            postgres_ddl(document)

    def test_declines_invalid_relationship_and_key_positions(self):
        document = fixture()
        document['schema'][1]['relationships'][0]['to'].reverse()
        with self.assertRaisesRegex(UnsupportedArtifact, 'declared local'):
            postgres_ddl(document)
        document['schema'][0]['properties'][0]['primaryKeyPosition'] = 1
        with self.assertRaisesRegex(UnsupportedArtifact, 'positions'):
            postgres_ddl(document)
