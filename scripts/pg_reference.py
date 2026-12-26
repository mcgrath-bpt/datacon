"""Execute only the reviewed delivery SQL subset in disposable PostgreSQL sessions."""

from contextlib import closing
import csv
import io
import json
import re
import sqlite3

from replay import sha

# Dependency order of the two reviewed target queries. Business expressions live in the delivery.
STEPS = ("APPROVED_CUSTOMER", "UNIQUE_TOKEN", "CRM_MAP", "CURRENT_PRODUCT", "ACTIVITY_VERSION",
         "ACTIVITY_CLASSIFIED", "INTERACTION_LATEST", "GOLD_S04_INTERACTION", "ELIGIBLE",
         "DETAIL", "GOLD_S02_PRODUCT_ACTIVITY")


def reviewed_sql(project, batch, pin):
    path = f'build/snowflake/02_gold_{batch["batch_id"]}.sql'
    data = (project / path).read_bytes()
    sql = data.decode()
    setting, = re.findall(r"^SET AS_OF = '([^']+)';$", sql, re.M)
    template = sql.replace(f"SET AS_OF = '{setting}';", "SET AS_OF = ?;")
    if setting != batch["as_of"] or sha(template.encode()) != pin:
        raise ValueError("Unreviewed delivery SQL or cutoff")
    return path, sha(data), template


def translate(query):
    """Translate the syntax used by this pinned template only."""
    query = (query.replace("TO_DATE(TO_TIMESTAMP_NTZ($AS_OF))", "current_setting('datacon.cutoff')::date")
             .replace("TO_TIMESTAMP_NTZ($AS_OF)", "current_setting('datacon.cutoff')::timestamptz")
             .replace("::NUMBER", "::numeric")
             .replace("TRY_TO_NUMBER(", "pg_temp.try_number(")
             .replace("TRY_TO_TIMESTAMP_NTZ(", "pg_temp.try_timestamp(")
             .replace("COUNT_IF(u.provider_key IS NULL)", "COUNT(*) FILTER (WHERE u.provider_key IS NULL)")
             .replace("DATEDIFF(day,", "pg_temp.days_between(")
             .replace("IFF(", "pg_temp.choose_timestamp("))
    # Snowflake anchors the expression implicitly.
    query = re.sub(r"REGEXP_LIKE\((\w+),'([^']+)'\)", r"(\1 ~ '^(\2)$')", query)
    if "QUALIFY" in query:
        base, condition = query.split("QUALIFY ")
        keys, order = re.fullmatch(r"ROW_NUMBER\(\) OVER\(PARTITION BY (.+) ORDER BY (.+)\)=1",
                                   condition.strip()).groups()
        query = base.replace("SELECT *", f"SELECT DISTINCT ON ({keys}) *", 1) + f" ORDER BY {keys}, {order}"
    return query


def queries(template):
    for name in STEPS:
        query, = re.findall(rf"CREATE OR REPLACE TEMP TABLE {name} AS\n([^;]+);", template)
        yield name, translate(query)


def prepare(cursor):
    cursor.execute("""
        SET LOCAL TIME ZONE 'UTC';
        SET LOCAL search_path = pg_catalog, pg_temp;
        SET LOCAL statement_timeout = '30s';
        CREATE FUNCTION pg_temp.try_number(v text) RETURNS numeric LANGUAGE SQL IMMUTABLE AS
          'SELECT CASE WHEN pg_input_is_valid(v, ''numeric'') THEN v::numeric END';
        CREATE FUNCTION pg_temp.try_timestamp(v text) RETURNS timestamptz LANGUAGE SQL STABLE AS
          'SELECT CASE WHEN pg_input_is_valid(v, ''timestamptz'') THEN v::timestamptz END';
        CREATE FUNCTION pg_temp.days_between(a timestamptz, b timestamptz) RETURNS integer LANGUAGE SQL STABLE AS
          'SELECT b::date - a::date';
        CREATE FUNCTION pg_temp.choose_timestamp(flag boolean, a timestamptz, b timestamptz)
          RETURNS timestamptz LANGUAGE SQL IMMUTABLE AS 'SELECT CASE WHEN flag THEN a ELSE b END';
    """)


def load_public(cursor, root, receipt, sources):
    from psycopg2.extras import execute_values

    created = set()
    paths = {p.name: p for p in root.rglob("*.manifest.json")}
    for batch in receipt["batches"]:
        raw = paths[batch["batch_id"] + ".manifest.json"].read_bytes()
        if sha(raw) != batch["manifest_sha256"]:
            raise ValueError("Changed manifest")
        manifest = json.loads(raw)
        for item in manifest["files"]:
            entity = item["source_entity"]
            if entity not in sources:
                continue
            table = "src_" + entity.replace("/", "_")
            if not all(re.fullmatch("[a-z][a-z0-9_]*", s) for s in (table, *item["columns"])):
                raise ValueError("Unsupported source identifier")
            if table not in created:
                fields = ", ".join(f'"{c}" text' for c in item["columns"])
                cursor.execute(f"CREATE TEMP TABLE {table} ({fields}, _batch_id text, _available_at timestamptz, _mode text)")
                created.add(table)
            data = (root / item["key"]).read_bytes()
            if sha(data) != item["sha256"]:
                raise ValueError("Changed CSV")
            rows = csv.reader(io.StringIO(data.decode(), newline=""), strict=True)
            next(rows)
            meta = [batch["batch_id"], batch["available_at"], manifest["load_mode"]]
            execute_values(cursor, f"INSERT INTO {table} VALUES %s",
                           ([v or None for v in row] + meta for row in rows))


def execute(cursor, steps, batch):
    cursor.execute("SELECT set_config('datacon.cutoff', %s, true)", (batch["as_of"],))
    for name, query in steps:
        cursor.execute(f"CREATE TEMP TABLE {name} AS {query}")
    result = {}
    for code in ("S02", "S04"):
        table, = [k for k in STEPS if k.startswith("GOLD_" + code + "_")]
        cursor.execute(f"SELECT * FROM {table}")
        result[code] = ([c.name for c in cursor.description], cursor.fetchall())
    cursor.execute("DROP TABLE " + ", ".join("pg_temp." + name for name in STEPS))
    return result


def reconcile(project, evidence, spec, report):
    """Rebuild the public tables twice. SQLite is used only for comparison."""
    from sqlalchemy import create_engine
    from toolchain_smoke import database_url

    receipt = report["delivery"]
    batches = receipt["batches"]
    steps = None
    for batch in batches:
        _, _, template = reviewed_sql(project, batch, spec["semantic_assets"]["sql_template"])
        if steps is None:
            steps = list(queries(template))
    sources = {s for code in ("S02", "S04") for s in report["scenarios"][code]["semantic"]["sources"]}
    engine = create_engine(database_url())
    checks = {}
    latest = {}
    try:
        with closing(sqlite3.connect((evidence / "model.sqlite").as_uri() + "?mode=ro", uri=True)) as reference:
            for attempt in range(2):
                with closing(engine.raw_connection()) as raw, raw.cursor() as cursor:
                    prepare(cursor)
                    load_public(cursor, evidence / "fixture/public_s3", receipt, sources)
                    for batch in batches:
                        key = batch["batch_id"]
                        for code, (columns, data) in execute(cursor, steps, batch).items():
                            model = report["scenarios"][code]["semantic"]
                            if columns != list(model["columns"])[2:]:
                                raise ValueError("PostgreSQL projection differs from ODCS")
                            expected = reference.execute(f'SELECT * FROM "{model["table"]}" WHERE snapshot_id=?', (key,))
                            actual = sorted(data)
                            if actual != sorted(row[2:] for row in expected):
                                raise ValueError(f"PostgreSQL row mismatch at {key} {code}")
                            check = {"rows": len(data), "sha256": sha(json.dumps(actual, default=str).encode())}
                            if attempt and checks[key][code] != check:
                                raise ValueError("PostgreSQL replay changed")
                            checks.setdefault(key, {})[code] = check
                            if key == report["scenarios"][code]["snapshot"]:
                                latest[code] = [dict(snapshot_id=key, as_of=batch["as_of"], **dict(zip(columns, row)))
                                                for row in data]
                    raw.rollback()
    finally:
        engine.dispose()
    report["postgresql"] = {"public_source_replays": 2, "snapshots": checks}
    return latest
