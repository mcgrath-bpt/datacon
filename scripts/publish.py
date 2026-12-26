"""Publish only the synthetic local proof to the private Compose catalogue."""

from importlib.metadata import version
import html
import json
import sys


def request(method, path, body=None):
    import requests

    response = requests.request(method, "http://openmetadata:8585/api/v1/" + path,
                                json=body, timeout=30, allow_redirects=False)
    if response.status_code not in (200, 201, 204):
        raise RuntimeError(f"{method} {path} failed ({response.status_code})")
    return response.json() if response.content else None


def asset(service, kind, database, schema, model, description):
    request("PUT", "services/databaseServices", {"name": service, "serviceType": kind})
    request("PUT", "databases", {"name": database, "service": service})
    request("PUT", "databaseSchemas", {"name": schema, "database": service + "." + database})
    parent = ".".join([service, database, schema])
    types = {"text": "TEXT", "date": "DATE", "bigint": "BIGINT", "timestamptz": "TIMESTAMPZ", "boolean": "BOOLEAN"}
    columns = [{"name": k, "dataType": types[v]} for k, v in model["columns"].items()]
    request("PUT", "tables", {"name": model["table"], "databaseSchema": parent,
                              "columns": columns, "description": description})
    table = request("GET", "tables/name/" + parent + "." + model["table"])
    if html.unescape(table["description"]) != description or [c["name"] for c in table["columns"]] != list(model["columns"]):
        raise RuntimeError("Asset read-back mismatch")
    return table["id"]


def publish(report):
    cases = report.get("scenarios")
    if cases is None:
        # Preserve retries for S2 receipts saved before the multi-scenario run.
        cases = {"S02": dict(report, quality="PASS")}
    elif set(cases) != {"S01", "S02", "S03", "S04", "S05"} or report["unmatched_engagements"] != 0:
        raise ValueError("Incomplete scenario report")
    elif report["stage"] != "complete":
        raise ValueError("Incomplete promotion")
    else:
        for case in cases.values():
            if list(case["observed"].values()) != case["expected_measures"]:
                raise ValueError("Unreconciled measures")
            for rate in case["rates"]:
                if rate["postgresql"] != rate["status"] or rate["status"] not in ("PASS", "ALERT"):
                    raise ValueError("Unverified rates")
            quality = "ALERT" if any(r["status"] == "ALERT" for r in case["rates"]) else "PASS"
            if quality != case["quality"]:
                raise ValueError("Incorrect domain alert")
    expected = "ALERT" if any(case["quality"] == "ALERT" for case in cases.values()) else "PASS"
    if report["outcome"] != expected:
        raise ValueError("Invalid publication outcome")
    for case in cases.values():
        if (case["quality"] not in ("PASS", "ALERT") or not case["checks"]
                or any(c["outcome"] != "PASS" for c in case["checks"].values())):
            raise ValueError("Only validated snapshots can be published")
    server = request("GET", "system/version")["version"]
    sdk = version("openmetadata-ingestion")
    if server != "2.0.5" or sdk != "2.0.5.1":
        raise RuntimeError("Unexpected catalogue version")
    receipt = {"server": server, "sdk": sdk, "run": report["run"]}
    if "scenarios" in report:
        receipt["scenarios"] = {code: publish_table(case, report["run"]) for code, case in cases.items()}
    else:
        receipt.update(publish_table(report, report["run"]))
    return receipt


def publish_table(report, run):
    model = report["semantic"]
    source = asset("opharma_reference", "CustomDatabase", "sqlite", "main", model,
                   "Synthetic SQLite reference. Logical columns from " + model["contract"])
    if "observed" in report:
        measures = ". ".join(f"{k} = {v}" for k, v in report["observed"].items())
        measures += ". Quality " + report["quality"] if report["rates"] else ". No rate defined"
        for rate in report["rates"]:
            measures += (f'. {rate["scope"]} {rate["status"]} {rate["numerator"]}/{rate["denominator"]}'
                         f' threshold {rate["threshold"]}')
    else:
        measures = f'{model["measure"]} = {report["total"]}'
    description = (f'{model["annotations"]["Grain"]}. Snapshot {report["snapshot"]} at {report["as_of"]}. '
                   f'{report["expected"]} rows. {measures}. '
                   f'GX PASS ({len(report["checks"])} checks). Run {run}. '
                   f'[Contract]({model["contract"]}) [Model]({model["model"]})')
    target = asset("opharma", "Postgres", "datacon", "workspace", model, description)
    request("PUT", "lineage", {"edge": {"fromEntity": {"id": source, "type": "table"},
                                       "toEntity": {"id": target, "type": "table"}}})
    edges = request("GET", "lineage/table/" + target)["upstreamEdges"]
    if sum(e["fromEntity"] == source and e["toEntity"] == target for e in edges) != 1:
        raise RuntimeError("Lineage read-back mismatch")
    return {"source": source, "target": target}


if __name__ == "__main__":
    print(json.dumps(publish(json.load(sys.stdin))))
