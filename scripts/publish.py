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
    types = {"text": "TEXT", "date": "DATE", "bigint": "BIGINT", "timestamptz": "TIMESTAMPZ"}
    columns = [{"name": k, "dataType": types[v]} for k, v in model["columns"].items()]
    request("PUT", "tables", {"name": model["table"], "databaseSchema": parent,
                              "columns": columns, "description": description})
    table = request("GET", "tables/name/" + parent + "." + model["table"])
    if html.unescape(table["description"]) != description or [c["name"] for c in table["columns"]] != list(model["columns"]):
        raise RuntimeError("Asset read-back mismatch")
    return table["id"]


def publish(report):
    if (report["outcome"] != "PASS" or not report["checks"]
            or any(c["outcome"] != "PASS" for c in report["checks"].values())):
        raise ValueError("Only validated snapshots can be published")
    server = request("GET", "system/version")["version"]
    sdk = version("openmetadata-ingestion")
    if server != "2.0.5" or sdk != "2.0.5.1":
        raise RuntimeError("Unexpected catalogue version")
    model = report["semantic"]
    source = asset("opharma_reference", "CustomDatabase", "sqlite", "main", model,
                   "Synthetic SQLite reference. Logical columns from " + model["contract"])
    description = (f'{model["annotations"]["Grain"]}. Snapshot {report["snapshot"]} at {report["as_of"]}. '
                   f'{report["expected"]} rows. {model["measure"]} = {report["total"]}. '
                   f'GX PASS ({len(report["checks"])} checks). Run {report["run"]}. '
                   f'[Contract]({model["contract"]}) [Model]({model["model"]})')
    target = asset("opharma", "Postgres", "datacon", "workspace", model, description)
    request("PUT", "lineage", {"edge": {"fromEntity": {"id": source, "type": "table"},
                                       "toEntity": {"id": target, "type": "table"}}})
    edges = request("GET", "lineage/table/" + target)["upstreamEdges"]
    if sum(e["fromEntity"] == source and e["toEntity"] == target for e in edges) != 1:
        raise RuntimeError("Lineage read-back mismatch")
    return {"server": server, "sdk": sdk, "run": report["run"], "source": source, "target": target}


if __name__ == "__main__":
    print(json.dumps(publish(json.load(sys.stdin))))
