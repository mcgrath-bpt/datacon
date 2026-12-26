"""Publish retained synthetic evidence with verified catalogue and SDK versions."""

from importlib.metadata import version
import json
import sys

from catalogue_assets import asset, edge, namespace, assets
from catalogue_quality import history
from catalogue_api import login, request


def validate(report):
    cases = report.get("scenarios")
    if cases is None:
        # Preserve retries for S2 receipts saved before the multi-scenario run.
        cases = {"S02": dict(report, quality="PASS")}
    elif set(cases) != {"S01", "S02", "S03", "S04", "S05"} or report["unmatched_engagements"] != 0:
        raise ValueError("Incomplete scenario report")
    elif report["stage"] != "complete":
        raise ValueError("Incomplete promotion")
    else:
        for code, case in cases.items():
            if "catalogue" in report:
                model = case["semantic"]
                required = {"properties", "reconciliation", "uniqueGrain"}
                required.update(k + ".required" for k in model["required"])
                required.update(k + ".minimum" for k in model["minimum"])
                bound = report["bundle"]["scenarios"][code]
                example = bound["example"]
                if (required != set(case["checks"]) or bound["table"] != model["table"]
                        or report["reference"] != report["bundle"]["reference"]
                        or bound["snapshot"] != case["snapshot"] or example["quality"] != case["quality"]
                        or example["measures"] != case["observed"]
                        or example["rates"] != [dict(r, scenario=code, snapshot_id=case["snapshot"]) for r in case["rates"]]):
                    raise ValueError("Incomplete checks or inconsistent semantic evidence")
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
    return cases


def publish(report):
    failed = report.get("outcome") in ("FAIL", "NO_DATA", "ERROR") and report.get("finished")
    cases = {} if failed else validate(report)
    server = request("GET", "system/version")["version"]
    sdk = version("openmetadata-ingestion")
    if server != "2.0.5" or sdk != "2.0.5.1":
        raise RuntimeError("Unexpected catalogue version")
    receipt = {"server": server, "sdk": sdk, "run": report["run"]}
    if failed or "catalogue" in report:
        receipt["scenarios"], tables = assets(report)
        receipt["quality"] = history(report, tables)
        receipt["outcome"] = report["outcome"]
        if not failed:
            for label, mapping in report["catalogue"].items():
                used = ({k for case in receipt["scenarios"].values() for k in case["inputs"]}
                        if label == "source" else {c["semantic"]["table"] for c in cases.values()})
                objects = mapping["objects"]
                receipt.setdefault("unmapped", {})[label] = {
                    "contract": mapping["unmapped"], "excluded": sorted(set(objects) - used),
                    "objects": sorted({k for obj in objects.values() for k in obj["unmapped"]}),
                    "properties": sorted({"businessName"} | {k for obj in objects.values()
                                          for col in obj["columns"].values() for k in col["unmapped"]}),
                    "authoritative": report["bundle"]["contracts"][label]["url"]}
    elif "scenarios" in report:
        receipt["scenarios"] = {code: publish_table(case, report["run"]) for code, case in cases.items()}
    else:
        receipt.update(publish_table(report, report["run"]))
    return receipt


def publish_table(report, run):
    model = report["semantic"]
    source = asset(namespace("opharma_reference", "CustomDatabase", "sqlite", "main"), model["table"], model["columns"],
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
    target = asset(namespace("opharma", "Postgres", "datacon", "workspace"), model["table"], model["columns"], description)
    edge(source, target, "SQLite reference run " + run)
    return {"source": source, "target": target}


if __name__ == "__main__":
    login(sys.argv[1:] == ["--remote"])
    print(json.dumps(publish(json.load(sys.stdin))))
