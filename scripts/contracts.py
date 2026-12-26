#!/usr/bin/env python3
"""Validate ODCS 3.1/3.2 JSON or YAML against hashed, offline platform schemas."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def schema_for(version, root=ROOT):
    import jsonschema
    from referencing import Registry

    versions = {'v3.1.0': '3.1.0', 'v3.2.0': '3.2.0'}
    if version not in versions:
        raise ValueError('Supported apiVersion values are v3.1.0 and v3.2.0')
    manifest = json.loads((root / 'platform/schemas.json').read_text())
    entry = manifest['schemas'][versions[version]]
    data = (root / 'platform' / entry['path']).read_bytes()
    if hashlib.sha256(data).hexdigest() != entry['sha256']:
        raise ValueError('ODCS schema integrity mismatch')
    schema = json.loads(data)
    validator = jsonschema.validators.validator_for(schema)
    validator.check_schema(schema)
    # An empty registry has no network retriever. External refs fail closed.
    return validator(schema, registry=Registry())


def validate(document):
    if not isinstance(document, dict):
        raise ValueError('Contract must be an object')
    validator = schema_for(document.get('apiVersion'))
    # Do not include data values or upstream error messages in diagnostics.
    errors = sorted({('/' + '/'.join(map(str, error.absolute_path)), str(error.validator))
                     for error in validator.iter_errors(document)})
    return {'valid': not errors, 'apiVersion': document['apiVersion'],
            'errors': [{'path': path, 'rule': rule} for path, rule in errors]}


class DuplicateKeyError(ValueError):
    """A mapping contains a repeated key."""


def unique_mapping(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKeyError
        result[key] = value
    return result


def load_contract(data, suffix):
    if suffix.lower() not in ('.yaml', '.yml'):
        return json.loads(data, object_pairs_hook=unique_mapping)

    import yaml

    merge_key = object()
    checked_mappings = set()

    class ContractLoader(yaml.SafeLoader):
        def flatten_mapping(self, node):
            # Check explicit entries before YAML merge expansion. Explicit keys
            # can still override values inherited from an anchor.
            if node not in checked_mappings:
                checked_mappings.add(node)
                unique_mapping((merge_key if key.tag == 'tag:yaml.org,2002:merge'
                                else self.construct_object(key), None)
                               for key, _ in node.value)
            super().flatten_mapping(node)

    return yaml.load(data, Loader=ContractLoader)


def main():
    from contract_artifacts import UnsupportedArtifact, inventory, postgres_ddl

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('contract', type=Path)
    parser.add_argument('--artifact', choices=('inventory', 'postgres-ddl'),
                        help='Include a scoped identity inventory or PostgreSQL DDL in the JSON report.')
    args = parser.parse_args()
    report = {}
    try:
        data = args.contract.read_bytes()
        report['source_sha256'] = hashlib.sha256(data).hexdigest()
        document = load_contract(data, args.contract.suffix)
        report.update(validate(document))
        if report['valid'] and args.artifact:
            identities = inventory(document)
            if args.artifact == 'postgres-ddl':
                report['ddl'] = postgres_ddl(document)
            report['inventory'] = identities
            report['unmapped_contract_fields'] = sorted(set(document) - {'id', 'apiVersion', 'schema'})
    except UnsupportedArtifact as error:
        report.update(valid=False, error='UnsupportedArtifact', next_step=str(error))
    except DuplicateKeyError:
        report.update(valid=False, error='DuplicateKeyError',
                      next_step='Remove duplicate mapping keys from the contract.')
    except Exception as error:
        # YAML/parser exceptions can contain the full input, so expose only type.
        report.update(valid=False, error=type(error).__name__,
                      next_step='Check the file, supported apiVersion and platform schema hashes.')
    print(json.dumps(report, indent=2))
    return 0 if report['valid'] else 1


if __name__ == '__main__':
    sys.exit(main())
