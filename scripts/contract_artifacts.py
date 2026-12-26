"""Generate PostgreSQL DDL for an explicit subset of schema-validated ODCS."""

import re


class UnsupportedArtifact(ValueError):
    """The contract cannot be faithfully represented by this generator."""


METADATA = {
    'id', 'name', 'businessName', 'description', 'tags', 'authoritativeDefinitions',
    'dataGranularityDescription', 'classification', 'criticalDataElement', 'examples',
    'logicalType', 'deprecated', 'synonyms',
}
TYPES = re.compile(
    r'(?:smallint|integer|int|bigint|text|boolean|date|timestamp(?: with(?:out)? time zone)?'
    r'|(?:numeric|decimal)(?:\([1-9][0-9]{0,2}, *[0-9]{1,3}\))?'
    r'|(?:varchar|character varying)(?:\([1-9][0-9]{0,5}\))?)'
)


def identify(items):
    result = {}
    for item in items:
        identity = item.get('id', item.get('name'))
        if not identity or identity in result:
            raise UnsupportedArtifact('Missing or duplicate identity within an ODCS scope.')
        result[identity] = item
    return result


def inventory(document):
    objects = []
    for identity, table in identify(document.get('schema', [])).items():
        rules = {}
        for rule_id, rule in identify(table.get('quality', [])).items():
            rules[rule_id] = rule.get('type', 'library')
        columns = {}
        for column_id, column in identify(table.get('properties', [])).items():
            columns[column_id] = {
                'name': column['name'],
                'rules': {rule_id: rule.get('type', 'library')
                          for rule_id, rule in identify(column.get('quality', [])).items()},
            }
        objects.append({'id': identity, 'name': table['name'], 'rules': rules, 'columns': columns})
    return {'contract_id': document['id'], 'objects': objects}


def check_fields(element, supported):
    if set(element) - METADATA - supported:
        raise UnsupportedArtifact('Unsupported schema or column fields for PostgreSQL generation.')
    if any(rule.get('type', 'library') != 'text' for rule in element.get('quality', [])):
        raise UnsupportedArtifact('Executable ODCS quality rules require a separate supported runner.')


def identifier(name):
    if not name or '\0' in name or len(name.encode('utf-8')) > 63:
        raise UnsupportedArtifact('Invalid PostgreSQL identifier length or content.')
    return '"' + name.replace('"', '""') + '"'


def sql_name(element):
    return identifier(element.get('physicalName', element['name']))


def column_definition(column):
    check_fields(column, {'physicalName', 'physicalType', 'required', 'unique', 'primaryKey',
                          'primaryKeyPosition', 'relationships', 'quality'})
    sql_type = column.get('physicalType', '').lower()
    if not TYPES.fullmatch(sql_type):
        raise UnsupportedArtifact('Unsupported PostgreSQL physical column type.')
    if not column.get('primaryKey') and column.get('primaryKeyPosition', -1) != -1:
        raise UnsupportedArtifact('Primary key position declared on a non-key column.')
    return (sql_name(column) + ' ' + sql_type
            + (' NOT NULL' if column.get('required') or column.get('primaryKey') else '')
            + (' UNIQUE' if column.get('unique') else ''))


def reference(ref, tables):
    if '.' in ref and '/' not in ref and ref.count('.') == 1:
        table, column = ref.split('.')
        for obj in tables.values():
            if obj['name'] == table:
                for prop in obj['properties']:
                    if prop['name'] == column:
                        return obj, sql_name(prop)
    parts = ref.removeprefix('/').split('/')
    if len(parts) == 4 and parts[::2] == ['schema', 'properties']:
        obj = tables.get(parts[1])
        if obj and obj.get('id') == parts[1]:
            for prop in obj['properties']:
                if prop.get('id') == parts[3]:
                    return obj, sql_name(prop)
    raise UnsupportedArtifact('Only resolved local ODCS relationship references are supported.')


def postgres_ddl(document):
    tables = identify(document.get('schema', []))
    if len({table['name'] for table in tables.values()}) != len(tables):
        raise UnsupportedArtifact('Duplicate logical table name.')
    physical_names = set()
    definitions = []
    relations = []
    eligible_keys = {}
    for table in tables.values():
        check_fields(table, {'physicalName', 'physicalType', 'properties', 'relationships', 'quality'})
        if table.get('physicalType') != 'table' or not table.get('properties'):
            raise UnsupportedArtifact('PostgreSQL generation requires a non-empty table schema.')
        table_name = sql_name(table)
        columns = table['properties']
        names = [sql_name(prop) for prop in columns]
        if (table_name in physical_names or len(set(names)) != len(names)
                or len({prop['name'] for prop in columns}) != len(columns)):
            raise UnsupportedArtifact('Duplicate PostgreSQL table or column name.')
        physical_names.add(table_name)
        constraints = [column_definition(prop) for prop in columns]
        keys = [prop for prop in columns if prop.get('primaryKey')]
        positions = [prop.get('primaryKeyPosition', 1 if len(keys) == 1 else -1) for prop in keys]
        if sorted(positions) != list(range(1, len(keys) + 1)):
            raise UnsupportedArtifact('Primary key positions must be consecutive and start at one.')
        unique = {(sql_name(prop),) for prop in columns if prop.get('unique')}
        if keys:
            primary = tuple(sql_name(prop) for _, prop in sorted(zip(positions, keys)))
            unique.add(primary)
            constraints.append('PRIMARY KEY (' + ', '.join(primary) + ')')
        eligible_keys[table_name] = unique
        definitions.append(f'CREATE TABLE {table_name} (\n  ' + ',\n  '.join(constraints) + '\n);')
        relations.extend((table, None, link) for link in table.get('relationships', []))
        for prop in columns:
            relations.extend((table, prop, link) for link in prop.get('relationships', []))

    for table, prop, link in relations:
        if set(link) - {'from', 'to', 'type'} or link.get('type', 'foreignKey') != 'foreignKey':
            raise UnsupportedArtifact('Unsupported relationship fields or type.')
        source = link.get('from') if prop is None else None
        target = link['to']
        sources = ([(table, sql_name(prop))] if prop is not None else
                   [reference(ref, tables) for ref in (source if isinstance(source, list) else [source])])
        targets = [reference(ref, tables) for ref in (target if isinstance(target, list) else [target])]
        target_table = targets[0][0]
        if (len(sources) != len(targets) or any(obj is not table for obj, _ in sources)
                or any(obj is not target_table for obj, _ in targets)):
            raise UnsupportedArtifact('Foreign key columns must match in count and table scope.')
        source_names = tuple(name for _, name in sources)
        target_names = tuple(name for _, name in targets)
        if len(set(source_names)) != len(source_names) or target_names not in eligible_keys[sql_name(target_table)]:
            raise UnsupportedArtifact('Foreign key must reference a declared local unique or primary key.')
        definitions.append(f'ALTER TABLE {sql_name(table)} ADD FOREIGN KEY ({", ".join(source_names)}) '
                           f'REFERENCES {sql_name(target_table)} ({", ".join(target_names)});')
    if not definitions:
        raise UnsupportedArtifact('No table schemas supplied for PostgreSQL generation.')
    return '\n\n'.join(definitions) + '\n'
