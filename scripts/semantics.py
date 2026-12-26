"""Build a portable semantic handoff from pinned delivery definitions and observed examples."""

from datetime import datetime
import json
import re
from urllib.parse import quote

from pg_reference import reviewed_sql
from replay import sha

ASSETS = {
    "scenarios": "contracts/scenarios.json",
    "access": "integrations/immuta/policy-intent-handoff.json",
    "history": "integrations/powerbi/PharmaCommercial.SemanticModel/definition/tables/Scenario Scorecard History.tmdl",
}
JOIN = {"left": "S01", "right": "S04", "keys": ["snapshot_id", "activity_key"], "cardinality": "one-to-one",
        "coverage": "every left row must resolve", "purpose": "activity existence only"}


def extension(contract, name):
    value, = [p["value"] for p in contract["customProperties"] if p["property"] == name]
    return value


def check_join(models, join):
    if join != JOIN:
        raise ValueError("Undeclared join")
    left, right = (models[join[side]] for side in ("left", "right"))
    if (left["key"] != join["keys"] or right["key"] != join["keys"]
            or left["snapshot"] != right["snapshot"] or left["as_of"] != right["as_of"]):
        raise ValueError("Incompatible join grain or reporting cutoff")


def check_scope(records):
    """Only a single snapshot, scenario and scope can contribute to a rate."""
    identities = {(r["snapshot_id"], r["scenario"], r["scope"]) for r in records}
    if len(identities) != 1 or len(records) != 1:
        raise ValueError("Expected one scorecard row at the declared grain")
    return records[0]


def check_grain(model, rows):
    keys = set()
    for row in rows:
        key = tuple(row[k] for k in model["key"])
        if None in key or key in keys or row["snapshot_id"] != model["snapshot"] or row["as_of"] != model["as_of"]:
            raise ValueError("Duplicate, incomplete or mixed-snapshot grain")
        keys.add(key)


def catalogue_mapping(registry):
    """Expose the reviewed physical mapping and report every field left in Git."""
    mapping = {}
    for label in ("source", "consumption"):
        contract = registry[label]
        objects = {}
        for obj in contract["schema"]:
            columns = {}
            for prop in obj["properties"]:
                columns[prop["name"]] = {k: prop[k] for k in ("classification", "logicalType", "businessName")}
                columns[prop["name"]]["unmapped"] = sorted(set(prop) - set(columns[prop["name"]]) - {"name"})
            objects[obj["physicalName"]] = {
                "name": obj["name"], "columns": columns,
                "unmapped": sorted(set(obj) - {"name", "physicalName", "properties"})}
        mapping[label] = {"team": contract["team"], "objects": objects,
                          "unmapped": sorted(set(contract) - {"team", "schema", "id", "version"})}
    return mapping


def build(project, spec, report, rows):
    base = spec["repository"].removesuffix(".git") + "/blob/" + spec["commit"] + "/" + spec["subdirectory"] + "/"
    pins = spec["semantic_assets"]
    assets = {}
    for label, path in ASSETS.items():
        data = (project / path).read_bytes()
        if sha(data) != pins[label]:
            raise ValueError("Unreviewed semantic asset: " + label)
        assets[label] = data.decode()
    definitions = json.loads(assets["scenarios"])
    policy = json.loads(assets["access"])
    history = assets["history"]
    registry = {p.name.removesuffix(".odcs.json"): json.loads(p.read_bytes())
                for p in (project / "contracts/odcs").glob("*.odcs.json")}
    fingerprint = sha(json.dumps(registry, sort_keys=True, separators=(",", ":")).encode())
    if fingerprint != report["delivery"]["registry_sha256"]:
        raise ValueError("Different registry")
    report["catalogue"] = catalogue_mapping(registry)
    semantics = extension(registry["pipeline"], "scenarioSemantics")
    visual = registry["visualization"]
    annotations = dict(re.findall(r"annotation ODCS(\w+) = (.+)", history))
    if (annotations["ContractId"], annotations["ContractVersion"], annotations["RegistrySHA256"]) != (
            visual["id"], visual["version"], fingerprint):
        raise ValueError("Stale scorecard binding")
    scorecard, = [o for o in visual["schema"] if o["physicalName"] == annotations["SourceObject"]]
    if re.findall(r"sourceColumn: (\w+)", history) != [p["name"] for p in scorecard["properties"]]:
        raise ValueError("Scorecard columns differ")
    sources = {o["name"]: o["physicalName"] for o in registry["source"]["schema"]}
    targets = {o["name"]: o for o in registry["consumption"]["schema"]}
    batches = {b["batch_id"]: b for b in report["delivery"]["batches"]}
    models = {}
    for item in definitions["scenarios"]:
        code = item["id"]
        case = report["scenarios"][code]
        model = case["semantic"]
        obj = targets[item["output"]]
        view = model["annotations"]["SourceObject"]
        access, = [p for p in policy["policies"] if p["view"] == view]
        if (obj["physicalName"] != model["table"] or model["key"] != ["snapshot_id", *item["primary_key"]]
                or obj["dataGranularityDescription"] != model["annotations"]["Grain"]
                or access["asset_id"] != "urn:pharma:consumption:" + item["output"]):
            raise ValueError("Inconsistent output, grain or policy")
        snapshot = case["snapshot"]
        cutoff = case["as_of"]
        if (cutoff != batches[snapshot]["as_of"] or
                (item["cadence"] == "weekly Monday" and datetime.fromisoformat(cutoff).weekday() != 0)):
            raise ValueError("Invalid publication cutoff")
        path, digest, _ = reviewed_sql(project, batches[snapshot], pins["sql_template"])
        model["sources"] = {key: sources[key] for key in item["sources"]}
        example = {**model, "snapshot": snapshot, "as_of": cutoff, "access_intent": access,
                   "nullable": [c for c in model["columns"] if c not in model["required"]],
                   "definition": item, "time_rules": semantics["S" + str(int(code[1:]))],
                   "sql": {"url": base + path, "sha256": digest, "native_execution": "NOT_EXECUTED"},
                   "units": {k: "fraction" if v.startswith("DIVIDE(") else "count" for k, v in model["measures"].items()}}
        check_grain(example, rows[code])
        example["null_counts"] = {k: sum(r[k] is None for r in rows[code]) for k in example["nullable"]}
        example["zero_counts"] = {k: sum(r[k] == 0 for r in rows[code])
                                  for k, kind in model["columns"].items() if kind in ("bigint", "boolean")}
        models[code] = example
        for rate in case["rates"]:
            if rate["threshold"] != item["alert_threshold"]:
                raise ValueError("Rate threshold differs from scenario")
    check_join(models, JOIN)
    return {"version": 1, "reference": spec["commit"], "registry_sha256": fingerprint,
            "contracts": {k: {"id": v["id"], "version": v["version"], "url": base + f"contracts/odcs/{k}.odcs.json"}
                          for k, v in registry.items()},
            "definitions": {k: {"url": base + quote(v), "sha256": pins[k]} for k, v in ASSETS.items()},
            "timezone": definitions["timezone"], "delivery": extension(registry["source"], "deliverySemantics"),
            "access_boundary": policy["evaluator_boundary"], "joins": [JOIN], "scenarios": models,
            "quality": {**extension(visual, "tmdl"), "empty": definitions["empty_denominator_status"],
                        "operator": definitions["threshold_operator"], "scope": ["snapshot_id", "scenario", "scope"],
                        "dax": dict(re.findall(r"measure '([^']+)' = (.+)", history))}}


def add_examples(bundle, report):
    for code, model in bundle["scenarios"].items():
        case = report["scenarios"][code]
        model["example"] = {"rows": case["expected"], "measures": case["observed"], "quality": case["quality"],
                            "rates": [dict(r, snapshot_id=case["snapshot"], scenario=code)
                                      for r in case["rates"]]}
        model["row_source"] = "PostgreSQL public CSV transformation" if code in ("S02", "S04") else "SQLite reference"
