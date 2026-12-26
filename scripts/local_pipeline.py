"""Reconcile five pinned scenario snapshots with reviewed PostgreSQL projections and measure checks."""

from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import uuid
from urllib.parse import quote

from reference import PLATFORM, database_snapshot, input_hashes, verify_publication, verify_replay
from replay import inspect_delivery
import pg_reference
import semantics

TYPES = {"string": "text", "date": "date", "timestamp": "timestamptz", "integer": "bigint", "boolean": "boolean"}


def read(path):
    return json.loads(path.read_text())


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def bundle(project, spec, pin):
    registry = {p.name.removesuffix(".odcs.json"): read(p) for p in (project / "contracts/odcs").glob("*.odcs.json")}
    contract = registry["consumption"]
    obj, = [o for o in contract["schema"] if o["name"] == pin["object"]]
    props = obj["properties"]
    columns = {p["name"]: TYPES[p["logicalType"]] for p in props}
    if len(columns) != len(props) or not all(re.fullmatch("[a-z][a-z0-9_]{0,50}", k)
                                            for k in [*columns, obj["physicalName"]]):
        raise ValueError("Invalid SQL identifier")
    keys = sorted((p["primaryKeyPosition"], p["name"]) for p in props if p.get("primaryKey"))
    rule, = obj["quality"]
    if (not keys or rule["type"] != "sql" or rule["name"] != "uniqueGrain" or rule["mustBe"] != 0
            or rule["severity"] != "error" or any(p.get("quality") for p in props)):
        raise ValueError("Unsupported quality mapping")
    model = (project / pin["model"]).read_text()
    if hashlib.sha256(model.encode()).hexdigest() != pin["model_sha256"]:
        raise ValueError("Unreviewed TMDL revision")
    annotations = dict(re.findall(r"annotation ODCS(\w+) = (.+)", model))
    table, = re.findall(r"^table '([^']+)'$", model, re.M)
    measures = dict(re.findall(r"measure '([^']+)' = (.+)", model))
    if len(measures) != len(pin["measures"]):
        raise ValueError("Unexpected measure count")
    if (annotations["ContractId"] != contract["id"] or annotations["ContractVersion"] != contract["version"]
            or annotations["RegistrySHA256"] != digest(registry)
            or annotations["SourceObject"] != obj["physicalName"] + "_current"
            or re.findall(r"sourceColumn: (\w+)", model) != list(columns)
            or not annotations["Grain"]):
        raise ValueError("Model and contract disagree")
    base = spec["repository"].removesuffix(".git") + "/blob/" + spec["commit"] + "/" + spec["subdirectory"] + "/"
    return {"annotations": annotations, "columns": columns, "table": obj["physicalName"],
            "required": [p["name"] for p in props if p["required"]], "key": [k for _, k in keys],
            "name": table, "measures": measures, "minimum": pin.get("minimum", {}), "model": base + quote(pin["model"]),
            "model_sha256": hashlib.sha256(model.encode()).hexdigest(),
            "contract": base + "contracts/odcs/consumption.odcs.json"}


def extract(name, report):
    from contracts import validate

    spec = read(PLATFORM / "platform/reference.json")
    project = Path("/workspaces") / name / spec["subdirectory"]
    evidence = Path("/workspaces/.datacon-evidence") / name
    summary = read(evidence / "summary.json")
    db = evidence / "model.sqlite"
    if (not summary["passed"] or summary["reference_commit"] != spec["commit"]
            or summary["file_sha256"] != input_hashes(project, evidence / "fixture")
            or not db.is_file() or summary["table_sha256"] != database_snapshot(db)):
        raise ValueError("Reference evidence changed")
    receipt = inspect_delivery(evidence / "fixture/public_s3", project / "contracts/odcs",
                               spec["expected_checkpoints"], previous=summary["delivery"])
    report["delivery"] = receipt
    replay = read(evidence / "replay.json")
    initial = read(evidence / "first-run.json")
    verify_replay(initial, replay, spec["expected_checkpoints"])
    verify_publication(db, receipt, replay)
    report.update(reference=spec["commit"], inputs_sha256=digest(summary["file_sha256"]), scenarios={})
    if report["inputs_sha256"] != spec["inputs_sha256"]:
        raise ValueError("Unreviewed reference inputs")
    if not validate(read(project / "contracts/odcs/consumption.odcs.json"))["valid"]:
        raise ValueError("Invalid consumption contract")
    rows = {}
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        for code, pin in spec["scenarios"].items():
            candidates = [k for k, point in initial["checkpoints"].items()
                          if code != "S05" or point["hydration"]["s5_weekly_consumption"]]
            snapshot = candidates[-1]
            point = replay["checkpoints"][snapshot]
            expected = point["reconciliation"]["tables"][pin["object"]]["expected_rows"]
            if snapshot != pin["snapshot"] or expected != pin["rows"]:
                raise ValueError("Unexpected snapshot or count")
            model = bundle(project, spec, pin)
            rates = [dict(r) for r in conn.execute(
                "SELECT scope,numerator,denominator,threshold,status FROM consumption_dq "
                "WHERE snapshot_id=? AND scenario=? ORDER BY scope", (snapshot, code))]
            for rate in rates:
                records = conn.execute(
                    "SELECT snapshot_id, scenario, scope, numerator, denominator, threshold, status "
                    "FROM visualization_scenario_scorecard WHERE snapshot_id=? AND scenario=? AND scope=?",
                    (snapshot, code, rate["scope"])).fetchall()
                score = semantics.check_scope(records)
                if any(score[k] != v for k, v in rate.items()):
                    raise ValueError("Scorecard differs from scoped rate")
            if rates != pin["rates"]:
                raise ValueError("Unexpected quality scope, rate or alert")
            report["scenarios"][code] = dict(snapshot=snapshot, as_of=point["hydration"]["as_of"],
                                             semantic=model, expected=expected, checks={}, rates=rates,
                                             expected_measures=pin["measures"])
            result = conn.execute(f'SELECT * FROM "{model["table"]}" WHERE snapshot_id=?', (snapshot,))
            if [col[0] for col in result.description] != list(model["columns"]):
                raise ValueError("Unexpected source schema")
            rows[code] = [dict(row) for row in result]
            for field, kind in model["columns"].items():
                if kind == "boolean":
                    for row in rows[code]:
                        if row[field] not in (0, 1):
                            raise ValueError("Invalid source boolean")
                        row[field] = bool(row[field])
    return rows


def checkpoint(url, table, report):
    import great_expectations as gx
    context = gx.get_context(mode="ephemeral")
    source = context.data_sources.add_postgres(name="warehouse", connection_string=url.render_as_string(hide_password=False))
    try:
        return run_suite(context, source, table, report)
    finally:
        # GX retains a SQL connection until the ephemeral context is collected.
        source.get_execution_engine().close()
        source.get_engine().dispose()


def run_suite(context, source, table, report):
    import great_expectations as gx
    import great_expectations.expectations as exp

    model = report["semantic"]
    asset = source.add_table_asset(name="snapshot", table_name=table)
    batch = asset.add_batch_definition_whole_table("snapshot")
    suite = context.suites.add(gx.ExpectationSuite(name="contract"))
    rules = {
        "properties": exp.ExpectTableColumnsToMatchOrderedList(column_list=list(model["columns"])),
        "reconciliation": exp.ExpectTableRowCountToEqual(value=report["expected"]),
        "uniqueGrain": exp.ExpectCompoundColumnsToBeUnique(column_list=model["key"]),
        **{k + ".required": exp.ExpectColumnValuesToNotBeNull(column=k) for k in model["required"]},
    }
    for column, minimum in model["minimum"].items():
        rules[column + ".minimum"] = exp.ExpectColumnValuesToBeBetween(column=column, min_value=minimum)
    for key, expectation in rules.items():
        expectation.meta = {"rule": key}
        suite.add_expectation(expectation)
    definition = context.validation_definitions.add(gx.ValidationDefinition(name="validate", data=batch, suite=suite))
    check = context.checkpoints.add(gx.Checkpoint(name="delivery", validation_definitions=[definition]))
    validation, = check.run().run_results.values()
    for result in validation.results:
        if result.exception_info and result.exception_info.get("raised_exception"):
            raise RuntimeError("GX execution error")
        config = result.expectation_config
        report["checks"][config.meta["rule"]] = {
            "outcome": "PASS" if result.success else "FAIL", "expectation": config.type,
            "parameters": config.kwargs, "observed": result.result.get("observed_value", result.result.get("unexpected_count"))}
    if set(report["checks"]) != set(rules):
        raise RuntimeError("Incomplete checkpoint")
    return validation.success


def rate_status(numerator, denominator, threshold):
    limit = Decimal(str(threshold))
    if not 0 <= numerator <= denominator or not 0 <= limit <= 1:
        return "FAIL"
    if denominator == 0:
        return "NO_DATA"
    return "ALERT" if numerator > denominator * limit else "PASS"


def quality(code, case):
    rates = case["rates"]
    scopes = {r["scope"] for r in rates}
    if code in ("S01", "S02") and scopes != {"ALL"}:
        return "FAIL"
    if code in ("S03", "S04") and scopes:
        return "FAIL"
    if code == "S05" and not scopes:
        return "NO_DATA"
    if len(scopes) != len(rates):
        return "FAIL"
    states = set()
    for r in rates:
        state = rate_status(r["numerator"], r["denominator"], r["threshold"])
        if state != r["status"] or state == "FAIL":
            return "FAIL"
        states.add(state)
    return "NO_DATA" if "NO_DATA" in states else "ALERT" if "ALERT" in states else "PASS"


def database_rate(conn, rate):
    from sqlalchemy import text

    return conn.scalar(text("""
        SELECT CASE WHEN n < 0 OR n > d OR t NOT BETWEEN 0 AND 1 THEN 'FAIL'
                    WHEN d = 0 THEN 'NO_DATA'
                    WHEN n > d * t THEN 'ALERT'
                    ELSE 'PASS' END
        FROM (SELECT CAST(:numerator AS numeric) n, CAST(:denominator AS numeric) d,
                     CAST(:threshold AS numeric) t) inputs
    """), {key: str(rate[key]) for key in ("numerator", "denominator", "threshold")})


def canonical(row):
    values = dict(row)
    for field in ("as_of", "occurred_at"):
        if isinstance(values.get(field), str):
            values[field] = datetime.fromisoformat(values[field])
    if "activity_date" in values:
        values["activity_date"] = str(values["activity_date"])
    return tuple(values.items())


def measure_values(conn, table, model, accelerated=False):
    """Recognise only the reviewed expressions. Never interpolate DAX into SQL."""
    from sqlalchemy import text

    values = {}
    source = "'" + model["name"] + "'"
    for label, expr in model["measures"].items():
        ratio = re.fullmatch(r"DIVIDE\(\[([^]]+)\], \[([^]]+)\]\)", expr)
        if ratio:
            n, d = (values[key] for key in ratio.groups())
            values[label] = f"{n}/{d}" if d else None
            continue
        mapping = {f"COUNTROWS({source})": "COUNT(*)"}
        for field, kind in model["columns"].items():
            ref = f"{source}[{field}]"
            if field in model["required"]:
                mapping[f"DISTINCTCOUNT({ref})"] = f'COUNT(DISTINCT "{field}")'
            if kind == "boolean":
                mapping[f"CALCULATE(COUNTROWS({source}), {ref} = TRUE())"] = f'COUNT(*) FILTER (WHERE "{field}")'
            if kind == "bigint":
                mapping[f"SUM({ref})"] = f'SUM("{field}")'
        sql = f"SELECT {mapping[expr]} FROM {table}"
        if accelerated:
            # A second scan in the same transaction can fall back to PostgreSQL.
            with conn.begin():
                conn.execute(text("SET LOCAL duckdb.force_execution = true"))
                plan = conn.scalars(text("EXPLAIN ANALYZE " + sql)).all()
                if not any("DuckDBScan" in line for line in plan):
                    raise RuntimeError("Missing accelerated plan")
            conn.execute(text("SET LOCAL duckdb.force_execution = true"))
        values[label] = int(conn.scalar(text(sql)))
    return values


def warehouse(rows, report):
    cases = report["scenarios"]
    if set(cases) != {"S01", "S02", "S03", "S04", "S05"}:
        raise ValueError("Incomplete scenario set")
    for code, case in cases.items():
        report["stage"] = code + ".input"
        if not rows[code]:
            return "NO_DATA"
        if any(row["snapshot_id"] != case["snapshot"] or row["as_of"] != case["as_of"] for row in rows[code]):
            return "FAIL"
        case["quality"] = quality(code, case)
        if case["quality"] in ("FAIL", "NO_DATA"):
            return case["quality"]
    from sqlalchemy import create_engine, text
    from toolchain_smoke import database_url

    url = database_url()
    engine = create_engine(url)
    stages = {code: "workspace.stage_" + uuid.uuid4().hex for code in cases}
    try:
        with engine.begin() as conn:
            for code, stage in stages.items():
                columns = cases[code]["semantic"]["columns"]
                schema = ", ".join(f'"{k}" {v}' for k, v in columns.items())
                values = ", ".join(":" + k for k in columns)
                conn.execute(text(f"CREATE TABLE {stage} ({schema})"))
                conn.execute(text(f"INSERT INTO {stage} VALUES ({values})"), rows[code])
        with engine.begin() as conn:
            conn.execute(text("LOCK TABLE " + ", ".join(stages.values()) + " IN SHARE MODE"))
            # Each consented activity must resolve to one accepted activity at the same cutoff.
            report["stage"] = "S01.S04.activity_key"
            missing = conn.scalar(text(f"""
                SELECT count(*) FROM {stages['S01']} a
                WHERE NOT EXISTS (SELECT 1 FROM {stages['S04']} b
                                  WHERE a.snapshot_id=b.snapshot_id AND a.activity_key=b.activity_key)
            """))
            report["unmatched_engagements"] = missing
            if missing:
                return "FAIL"
            for code, stage in stages.items():
                case = cases[code]
                model = case["semantic"]
                report["stage"] = code + ".rates"
                for rate in case["rates"]:
                    rate["postgresql"] = database_rate(conn, rate)
                    if rate["postgresql"] != rate["status"]:
                        return "FAIL"
                report["stage"] = code + ".checkpoint"
                if not checkpoint(url, stage, case):
                    return "FAIL"
                report["stage"] = code + ".reconciliation"
                actual = conn.execute(text(f"SELECT * FROM {stage}"))
                if sorted(map(canonical, actual.mappings())) != sorted(map(canonical, rows[code])):
                    return "FAIL"
                case["observed"] = measure_values(conn, stage, model)
                if list(case["observed"].values()) != case["expected_measures"]:
                    return "FAIL"
            report["stage"] = "accelerated measures"
            for code in ("S02", "S04"):
                with engine.connect() as accelerated:
                    case = cases[code]
                    values = measure_values(accelerated, stages[code], case["semantic"], accelerated=True)
                    if values != case["observed"]:
                        return "FAIL"
                    case["duckdb"] = values
            report["stage"] = "promotion"
            json.dumps(report)
            for code, stage in stages.items():
                target = cases[code]["semantic"]["table"]
                conn.execute(text(f'ALTER TABLE {stage} RENAME TO "{target}"'))
        report["stage"] = "complete"
        return "ALERT" if any(c["quality"] == "ALERT" for c in cases.values()) else "PASS"
    finally:
        with engine.begin() as conn:
            for stage in stages.values():
                conn.execute(text(f"DROP TABLE IF EXISTS {stage}"))
        engine.dispose()


def main(name):
    if not re.fullmatch(r"opharma-[0-9TZ-]+-[0-9a-f]{8}", name):
        raise ValueError("Invalid reference name")
    report = {"run": name, "outcome": "ERROR", "snowflake": "NOT_EXECUTED"}
    try:
        rows = extract(name, report)
        spec = read(PLATFORM / "platform/reference.json")
        project = Path("/workspaces") / name / spec["subdirectory"]
        report["stage"] = "semantic bindings"
        bundle = semantics.build(project, spec, report, rows)
        report["stage"] = "public SQL"
        evidence = Path("/workspaces/.datacon-evidence") / name
        rows.update(pg_reference.reconcile(project, evidence, spec, report))
        outcome = warehouse(rows, report)
        if outcome in ("PASS", "ALERT"):
            semantics.add_examples(bundle, report)
            report["bundle"] = bundle
        report["outcome"] = outcome
    except Exception as error:
        report["error"] = type(error).__name__
        import traceback
        traceback.print_tb(error.__traceback__, file=sys.stderr)
    report["finished"] = datetime.now(timezone.utc).isoformat()
    print(json.dumps(report))
    return int(report["outcome"] not in ("PASS", "ALERT"))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
