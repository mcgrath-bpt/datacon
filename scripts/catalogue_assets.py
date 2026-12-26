"""Project-qualified catalogue projections. Git owns the mapping, the UI owns annotations."""

from functools import lru_cache
from urllib.parse import quote

from catalogue_api import request

TYPES = {"text": "TEXT", "date": "DATE", "bigint": "BIGINT", "timestamptz": "TIMESTAMPZ", "boolean": "BOOLEAN"}


def ensure(path, fqn, body):
    existing = request("GET", path + "/name/" + quote(fqn, safe=""), optional=True)
    return existing or request("POST", path, body)


@lru_cache
def namespace(service, kind, database, schema):
    ensure("services/databaseServices", service, {"name": service, "serviceType": kind})
    ensure("databases", service + "." + database, {"name": database, "service": service})
    parent = ".".join([service, database, schema])
    ensure("databaseSchemas", parent, {"name": schema, "database": service + "." + database})
    return parent


def labels(mapping):
    owner = mapping["team"]
    team = ensure("teams", owner["name"], {"name": owner["name"], "teamType": "Group",
                                          "description": owner["description"]})
    ensure("classifications", "Datacon", {"name": "Datacon", "description": "Delivery classifications"})
    ensure("tags", "Datacon.synthetic", {"name": "synthetic", "classification": "Datacon",
                                        "description": "Synthetic public fixture"})
    ensure("glossaries", "Opharma", {"name": "Opharma", "description": "Opharma delivery terminology"})
    return team["id"]


def term(name, description):
    fqn = "Opharma." + name
    ensure("glossaryTerms", fqn, {"name": name, "glossary": "Opharma", "description": description})
    return [{"tagFQN": fqn, "source": "Glossary"}, {"tagFQN": "Datacon.synthetic", "source": "Classification"}]


def asset(parent, name, columns, description, team=None, tags=()):
    fqn = parent + "." + name
    fields = [{"name": k, "dataType": TYPES[v]} for k, v in columns.items()]
    body = {"name": name, "databaseSchema": parent, "columns": fields, "description": description}
    if team:
        body.update(owners=[{"id": team, "type": "team"}], tags=tags)
    path = "tables/name/" + fqn + "?fields=owners,tags"
    table = request("GET", path, optional=True)
    if not table:
        request("POST", "tables", body)
        table = request("GET", path)
    # Never replace UI descriptions, extra owners, column annotations or unrelated tags.
    if [(c["name"], c["dataType"]) for c in table["columns"]] != [(c["name"], c["dataType"]) for c in fields]:
        raise ValueError("Physical schema drift: " + fqn)
    changes = []
    for field, key in (("owners", "id"), ("tags", "tagFQN")):
        current = table.get(field) or []
        missing = [v for v in body.get(field, []) if v[key] not in {item[key] for item in current}]
        if missing:
            changes.append({"op": "add", "path": "/" + field, "value": current + missing})
    if changes:
        request("PATCH", "tables/" + table["id"], changes)
        table = request("GET", path)
    if team and (team not in {v["id"] for v in table["owners"]} or
                 not {v["tagFQN"] for v in tags} <= {v["tagFQN"] for v in table["tags"]}):
        raise ValueError("Owner or classification mismatch")
    return table["id"]


def edge(source, target, description):
    request("PUT", "lineage", {"edge": {"fromEntity": {"id": source, "type": "table"},
                                       "toEntity": {"id": target, "type": "table"},
                                       "lineageDetails": {"description": description}}})
    edges = request("GET", "lineage/table/" + target)["upstreamEdges"]
    if sum(e["fromEntity"] == source and e["toEntity"] == target for e in edges) != 1:
        raise RuntimeError("Lineage read-back mismatch")


def assets(report):
    audit = namespace("opharma_evidence", "CustomDatabase", "datacon", "validation")
    asset(audit, "pipeline", {"run": "text", "outcome": "text"}, "Logical Datacon validation receipts")
    tables = {"pipeline": audit + ".pipeline"}
    if report["outcome"] not in ("PASS", "ALERT"):
        return {}, tables

    bundle = report["bundle"]
    mappings = report["catalogue"]
    source_parent = namespace("opharma_public", "CustomDatabase", "fixture", "raw")
    reference = namespace("opharma_reference", "CustomDatabase", "sqlite", "main")
    warehouse = namespace("opharma", "Postgres", "datacon", "workspace")
    teams = {label: labels(mapping) for label, mapping in mappings.items()}
    sources = {}
    results = {}
    for code, model in bundle["scenarios"].items():
        name = model["table"]
        mapping = mappings["consumption"]["objects"][name]
        if (list(mapping["columns"]) != list(model["columns"]) or
                any(p["classification"] != "synthetic" for p in mapping["columns"].values())):
            raise ValueError("Unexpected consumption mapping")
        tags = term(mapping["name"], model["annotations"]["Grain"])
        description = (model["annotations"]["Grain"] + ". [ODCS](" + model["contract"] +
                       ") [TMDL](" + model["model"] + ")")
        target = asset(warehouse, name, model["columns"], description, teams["consumption"], tags)
        tables[code] = warehouse + "." + name
        destination = target
        provenance = f'Run {report["run"]} snapshot {model["snapshot"]} revision {report["reference"]}'
        if code not in ("S02", "S04"):
            destination = asset(reference, name, model["columns"], description, teams["consumption"], tags)
            edge(destination, target, provenance)
        upstream = {}
        contract = bundle["contracts"]["source"]
        for logical, raw in model["sources"].items():
            if raw not in sources:
                obj = mappings["source"]["objects"][raw]
                if obj["name"] != logical or any(p["classification"] != "synthetic" or p["logicalType"] != "string"
                                                 for p in obj["columns"].values()):
                    raise ValueError("Unexpected public mapping")
                sources[raw] = asset(source_parent, raw, dict.fromkeys(obj["columns"], "text"),
                                     logical + " [ODCS](" + contract["url"] + ")", teams["source"],
                                     term(raw, logical))
            upstream[raw] = sources[raw]
            edge(sources[raw], destination, "Declared inputs. " + provenance)
        results[code] = {"target": target, "inputs": upstream, "destination": destination}
    return results, tables
