"""Exercise the Datacon warehouse in a disposable, network-isolated cluster."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import platform
import re
import subprocess
import time

from qualify import assert_native

ROOT = Path(__file__).resolve().parents[1]
PG18 = 'pgduckdb/pgduckdb:18-v1.2.3@sha256:515797cd8728efa5fb5a291aaec3a4e8ceaf225923479c5563c2dbf121f6fa09'

FIXTURE = """
CREATE EXTENSION IF NOT EXISTS pg_duckdb;
CREATE ROLE blue LOGIN IN ROLE datacon_duckdb;
CREATE ROLE green LOGIN IN ROLE datacon_duckdb;
CREATE TABLE sales (tenant text, product integer, amount integer);
INSERT INTO sales VALUES ('blue', 1, 7), ('blue', 2, 4), ('green', 1, 99), ('hidden', 2, 500);
CREATE TABLE products (product integer PRIMARY KEY, label text);
INSERT INTO products VALUES (1, 'a'), (2, 'b');
CREATE TABLE private_sales AS SELECT * FROM sales;
ALTER TABLE sales ENABLE ROW LEVEL SECURITY;
ALTER TABLE sales FORCE ROW LEVEL SECURITY;
CREATE POLICY own_sales ON sales FOR SELECT USING (tenant = current_user);
CREATE VIEW visible_sales WITH (security_invoker = true) AS SELECT * FROM sales;
GRANT SELECT ON sales, products, visible_sales TO blue, green;
CREATE TABLE factors AS SELECT generate_series(1, 20000) AS n;
GRANT SELECT ON factors TO blue, green;
CREATE SEQUENCE arrivals;
GRANT SELECT, USAGE ON SEQUENCE arrivals TO blue, green;
"""

JOIN = 'SELECT label, amount FROM sales JOIN products USING (product) ORDER BY label'
SLOW = 'SELECT sum((a.n * b.n) % 17) FROM factors a CROSS JOIN factors b'
EXPECTED = {'blue': ['a|7', 'b|4'], 'green': ['a|99']}


def docker(*args, timeout=60):
    return subprocess.run(['docker', *args], cwd=ROOT, text=True, capture_output=True,
                          timeout=timeout, check=True).stdout.strip()


def query(container, role, sql, failure=None):
    command = ['docker', 'exec', '-i', container, 'psql', '-XqAt', '-U', role, '-d', 'postgres',
               '-v', 'ON_ERROR_STOP=1', '-v', 'VERBOSITY=verbose']
    result = subprocess.run(command, input=sql, text=True, capture_output=True, timeout=20)
    if failure:
        if result.returncode != 3 or not re.search(failure, result.stderr):
            raise RuntimeError(f'{role}: expected {failure}, received {result.stderr[:500]}')
        return result.stderr.splitlines()[0]
    elif result.returncode:
        raise RuntimeError(f'{role}: {result.stderr[:500]}')
    return result.stdout.strip().splitlines()


def check_session(container, role, accelerated):
    mode = 'on' if accelerated else 'off'
    settings = f"SET statement_timeout = '5s'; SET duckdb.force_execution = {mode};"
    rows = EXPECTED[role]
    queries = {
        'join': (JOIN, rows),
        'view': ('SELECT amount FROM visible_sales ORDER BY product', [row.split('|')[1] for row in rows]),
        'prepared': ('EXECUTE by_product(1)', [rows[0].split('|')[1]]),
    }
    plans = {}
    for name, (statement, expected) in queries.items():
        setup = settings
        if name == 'prepared':
            setup += 'PREPARE by_product(int) AS SELECT amount FROM sales WHERE product = $1;'
        output = query(container, role, f"{setup} EXPLAIN {statement}; SELECT 'results'; {statement};")
        boundary = output.index('results')
        plan = output[:boundary]
        if output[boundary + 1:] != expected or any('DuckDBScan' in line for line in plan) != accelerated:
            raise RuntimeError(f'{role} {mode} {name}: unexpected result or plan {output}')
        plans[name] = plan
    for sql, table in [('SELECT * FROM private_sales', 'private_sales'), ('DELETE FROM sales', 'sales')]:
        query(container, role, settings + sql + ';', 'permission denied for table ' + table)
    return plans


def concurrent_joins(container, role):
    # Sequence increments are visible across sessions before commit.
    barrier = """
        BEGIN;
        SET LOCAL statement_timeout = '5s';
        DO $$
        BEGIN
            PERFORM nextval('arrivals');
            WHILE (SELECT last_value FROM arrivals) < 2 LOOP
                PERFORM pg_sleep(0.01);
            END LOOP;
        END $$;
        SET LOCAL duckdb.force_execution = on;
    """
    return query(container, role, barrier + (JOIN + ';') * 5 + 'COMMIT;')


def exercise(container):
    query(container, 'postgres', FIXTURE)
    version = query(container, 'postgres', "SHOW server_version; SELECT extversion FROM pg_extension WHERE extname='pg_duckdb';")
    report = {'versions': version, 'plans': {}}
    for role in EXPECTED:
        privileges = query(container, role, """
            SELECT current_user, rolsuper, rolbypassrls, pg_has_role(relowner, 'USAGE')
            FROM pg_roles, pg_class WHERE rolname = current_user AND pg_class.oid = 'sales'::regclass;
        """)
        if privileges != [role + '|f|f|f']:
            raise RuntimeError(f'Unexpected privileges for {role}')
        for accelerated in (False, True):
            key = role + ('-duckdb' if accelerated else '-postgres')
            report['plans'][key] = check_session(container, role, accelerated)
    report['file_error'] = query(container, 'blue', "SELECT * FROM read_csv('/tmp/datacon-probe.csv');",
                                 r'LocalFileSystem.*disabled|disabled.*LocalFileSystem')
    report['cancellation'] = {}
    for mode in ('off', 'on'):
        settings = f"SET duckdb.force_execution = {mode}; SET statement_timeout = '250ms';"
        plan = query(container, 'blue', settings + 'EXPLAIN ' + SLOW + ';')
        if any('DuckDBScan' in line for line in plan) != (mode == 'on'):
            raise RuntimeError(f'Unexpected cancellation plan {plan}')
        report['cancellation'][mode] = query(container, 'blue', settings + SLOW + ';',
            r'57014:.*statement timeout|XX000:.*PGDuckDB.*Query cancelled')
        if query(container, 'blue', f'SET duckdb.force_execution = {mode}; {JOIN};') != EXPECTED['blue']:
            raise RuntimeError('Incorrect result after cancellation')
    with ThreadPoolExecutor(max_workers=2) as pool:
        sessions = [pool.submit(concurrent_joins, container, role) for role in EXPECTED]
        results = [session.result() for session in sessions]
    if results != [rows * 5 for rows in EXPECTED.values()]:
        raise RuntimeError('Concurrent query mismatch')
    report.update(passed=True, concurrent_sessions=2, joins_per_session=5,
                  statement_timeout_ms=250, local_file_denied=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pg18', action='store_true', help='Evaluate the pinned PostgreSQL 18 candidate')
    args = parser.parse_args()
    config = json.loads(docker('compose', '-f', 'compose.yaml', '--profile', 'core', 'config', '--format', 'json'))
    service = config['services']['warehouse']
    image = PG18 if args.pg18 else service['image']
    container = docker('run', '--detach', '--rm', '--network', 'none', '--cpus', str(service['cpus']),
                       '--memory', service['mem_limit'], '--shm-size', service['shm_size'],
                       '--tmpfs', '/probe', '-e', 'PGDATA=/probe/data', '-e', 'POSTGRES_HOST_AUTH_METHOD=trust',
                       image, *service['command'], timeout=240)
    try:
        architecture = assert_native(platform.machine(), docker('info', '--format', '{{.Architecture}}'))
        assert_native(platform.machine(), docker('image', 'inspect', '--format', '{{.Architecture}}', image))
        for _ in range(45):
            ready = docker('exec', container, 'sh', '-c',
                           'test "$(cat /proc/1/comm)" = postgres && pg_isready -q -U postgres && echo ready || true')
            if ready == 'ready':
                break
            time.sleep(1)
        else:
            raise RuntimeError('Warehouse readiness timeout')
        docker('exec', container, 'sh', '-c', "printf 'n\\n1\\n' > /tmp/datacon-probe.csv")
        report = exercise(container)
        print(json.dumps({'image': image, 'architecture': architecture, **report}, indent=2))
    finally:
        docker('stop', '--timeout', '10', container)


if __name__ == '__main__':
    main()
