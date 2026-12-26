"""Qualify one snapshot of the pinned delivery without executing its SQL or DAX here."""

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
import uuid
from urllib.parse import quote

from reference import PLATFORM, database_snapshot, input_hashes, verify_replay

TYPES = {"string": "text", "date": "date", "timestamp": "timestamptz", "integer": "bigint"}
MODEL = "integrations/powerbi/PharmaCommercial.SemanticModel/definition/tables/S2 Product Activity.tmdl"


def read(path):
    return json.loads(path.read_text())


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def bundle(project, spec):
    registry = {p.name.removesuffix(".odcs.json"): read(p) for p in (project / "contracts/odcs").glob("*.odcs.json")}
    contract = registry["consumption"]
    obj, = [o for o in contract["schema"] if o["name"] == "s02_product_activity"]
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
    model = (project / MODEL).read_text()
    if hashlib.sha256(model.encode()).hexdigest() != spec["s2"]["model_sha256"]:
        raise ValueError("Unreviewed TMDL revision")
    annotations = dict(re.findall(r"annotation ODCS(\w+) = (.+)", model))
    table, = re.findall(r"^table '([^']+)'$", model, re.M)
    measure, source, field = re.findall(r"measure '([^']+)' = SUM\('([^']+)'\[(\w+)\]\)", model)[0]
    if (annotations["ContractId"] != contract["id"] or annotations["ContractVersion"] != contract["version"]
            or annotations["RegistrySHA256"] != digest(registry)
            or annotations["SourceObject"] != obj["physicalName"] + "_current"
            or re.findall(r"sourceColumn: (\w+)", model) != list(columns)
            or source != table or columns.get(field) != "bigint" or not annotations["Grain"]):
        raise ValueError("Model and contract disagree")
    base = spec["repository"].removesuffix(".git") + "/blob/" + spec["commit"] + "/" + spec["subdirectory"] + "/"
    return {"annotations": annotations, "columns": columns, "table": obj["physicalName"],
            "required": [p["name"] for p in props if p["required"]], "key": [k for _, k in keys],
            "measure": measure, "sum_column": field, "model": base + quote(MODEL),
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
    replay = read(evidence / "replay.json")
    verify_replay(read(evidence / "first-run.json"), replay, spec["expected_checkpoints"])
    snapshot = list(replay["checkpoints"])[-1]
    point = replay["checkpoints"][snapshot]
    if not validate(read(project / "contracts/odcs/consumption.odcs.json"))["valid"]:
        raise ValueError("Invalid consumption contract")
    model = bundle(project, spec)
    report.update(reference=spec["commit"], inputs_sha256=digest(summary["file_sha256"]),
                  snapshot=snapshot, as_of=point["hydration"]["as_of"], semantic=model,
                  expected=point["reconciliation"]["tables"]["s02_product_activity"]["expected_rows"])
    pin = spec["s2"]
    if (snapshot != pin["snapshot"] or report["inputs_sha256"] != pin["inputs_sha256"]
            or report["expected"] != pin["rows"]):
        raise ValueError("Unreviewed reference inputs or snapshot")
    report["expected_total"] = pin["total"]
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        result = conn.execute(f'SELECT * FROM "{model["table"]}" WHERE snapshot_id=?', (snapshot,))
        if [col[0] for col in result.description] != list(model["columns"]):
            raise ValueError("Unexpected source schema")
        return [dict(zip(model["columns"], row)) for row in result]


def checkpoint(url, table, report):
    import great_expectations as gx
    import great_expectations.expectations as exp

    model = report["semantic"]
    context = gx.get_context(mode="ephemeral")
    source = context.data_sources.add_postgres(name="warehouse", connection_string=url.render_as_string(hide_password=False))
    asset = source.add_table_asset(name="snapshot", table_name=table)
    batch = asset.add_batch_definition_whole_table("snapshot")
    suite = context.suites.add(gx.ExpectationSuite(name="contract"))
    rules = {
        "properties": exp.ExpectTableColumnsToMatchOrderedList(column_list=list(model["columns"])),
        "reconciliation": exp.ExpectTableRowCountToEqual(value=report["expected"]),
        "uniqueGrain": exp.ExpectCompoundColumnsToBeUnique(column_list=model["key"]),
        **{k + ".required": exp.ExpectColumnValuesToNotBeNull(column=k) for k in model["required"]},
    }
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


def canonical(row):
    values = dict(row)
    if isinstance(values["as_of"], str):
        values["as_of"] = datetime.fromisoformat(values["as_of"])
    values["activity_date"] = str(values["activity_date"])
    return tuple(values.items())


def warehouse(rows, report):
    model = report["semantic"]
    if not rows:
        return "NO_DATA"
    if any(row["snapshot_id"] != report["snapshot"] or row["as_of"] != report["as_of"] for row in rows):
        return "FAIL"
    from sqlalchemy import create_engine, text
    from toolchain_smoke import database_url

    url = database_url()
    engine = create_engine(url)
    stage = "workspace.stage_" + uuid.uuid4().hex
    schema = ", ".join(f'"{k}" {v}' for k, v in model["columns"].items())
    values = ", ".join(":" + k for k in model["columns"])
    try:
        with engine.begin() as conn:
            conn.execute(text(f"CREATE TABLE {stage} ({schema})"))
            conn.execute(text(f"INSERT INTO {stage} VALUES ({values})"), rows)
        with engine.begin() as conn:
            conn.execute(text(f"LOCK TABLE {stage} IN SHARE MODE"))
            if not checkpoint(url, stage, report):
                return "FAIL"
            field = model["sum_column"]
            report["total"] = int(conn.scalar(text(f'SELECT SUM("{field}") FROM {stage}')))
            actual = conn.execute(text(f"SELECT * FROM {stage}"))
            if sorted(map(canonical, actual.mappings())) != sorted(map(canonical, rows)):
                return "FAIL"
            if report["total"] != sum(row[field] for row in rows) or report["total"] != report["expected_total"]:
                return "FAIL"
            json.dumps(report)
            conn.execute(text(f'ALTER TABLE {stage} RENAME TO "{model["table"]}"'))
        return "PASS"
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DROP TABLE IF EXISTS {stage}"))
        engine.dispose()


def main(name):
    if not re.fullmatch(r"opharma-[0-9TZ-]+-[0-9a-f]{8}", name):
        raise ValueError("Invalid reference name")
    report = {"run": name, "checks": {}, "outcome": "ERROR", "snowflake": "NOT_EXECUTED"}
    try:
        report["outcome"] = warehouse(extract(name, report), report)
    except Exception as error:
        report["error"] = type(error).__name__
        import traceback
        traceback.print_tb(error.__traceback__, file=sys.stderr)
    report["finished"] = datetime.now(timezone.utc).isoformat()
    print(json.dumps(report))
    return int(report["outcome"] != "PASS")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
