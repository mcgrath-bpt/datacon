"""Publish immutable external observations. No catalogue scheduler owns these rules."""

from datetime import datetime
import hashlib
import json
from urllib.parse import quote

from catalogue_api import request

STATUS = {"PASS": "Success", "ALERT": "Failed", "FAIL": "Failed", "NO_DATA": "Aborted", "ERROR": "Aborted"}
SEVERITY = {"PASS": "info", "ALERT": "warning", "FAIL": "error", "NO_DATA": "error", "ERROR": "error"}
ROOT = "dataQuality/"


def observations(report):
    instant = datetime.fromisoformat(report["finished"])
    if instant.tzinfo is None:
        raise ValueError("Missing timestamp offset")
    timestamp = int(instant.timestamp() * 1000)

    def event(code, rule, outcome, details):
        payload = {"scenario": code, "rule": rule, "outcome": outcome, "severity": SEVERITY[outcome],
                   "run": report["run"], "revision": report.get("reference"), "finished": report["finished"],
                   "snapshot": report.get("scenarios", {}).get(code, {}).get("snapshot"), "details": details}
        return {"timestamp": timestamp, "testCaseStatus": STATUS[outcome],
                "result": json.dumps(payload, sort_keys=True, separators=(",", ":"))}

    yield "pipeline", "run", event("pipeline", "run", report["outcome"],
                                   {"stage": report.get("stage"), "error": report.get("error")})
    for code, case in report.get("scenarios", {}).items():
        for rule, check in case.get("checks", {}).items():
            key = "gx_" + rule.replace(".", "_")
            yield code, key, event(code, rule, check["outcome"], check)
        for rate in case.get("rates", []):
            if rate.get("postgresql") == rate["status"]:
                key = "rate_" + hashlib.sha256(rate["scope"].encode()).hexdigest()[:16]
                yield code, key, event(code, key, rate["status"], rate)


def record(fqn, result):
    path = ROOT + "testCases/testCaseResults/" + quote(fqn, safe="")
    ts = result["timestamp"]

    def existing():
        rows = request("GET", f"{path}?startTs={ts - 1}&endTs={ts + 1}")["data"]
        return [row for row in rows if row["timestamp"] == ts]

    rows = existing()
    if not rows:
        request("POST", path, result)
        rows = existing()
    if len(rows) != 1 or any(rows[0].get(key) != value for key, value in result.items()):
        raise ValueError("Quality history conflict for " + fqn)


def history(report, tables):
    definitions = set()
    suites = set()
    cases = {}
    for code, key, result in observations(report):
        table = tables.get(code, tables["pipeline"])
        if table not in suites:
            request("PUT", ROOT + "testSuites/executable",
                    {"name": table + ".TestSuite", "basicEntityReference": table})
            suites.add(table)
        platform = "GreatExpectations" if key.startswith("gx_") else "Other"
        definition = "dataconExternal" + platform
        if definition not in definitions:
            request("PUT", ROOT + "testDefinitions", {"name": definition, "entityType": "TABLE",
                    "description": "Datacon saved external observations. No scheduled execution.",
                    "testPlatforms": [platform]})
            definitions.add(definition)
        name = "datacon_" + code + "_" + key
        case = request("PUT", ROOT + "testCases", {"name": name, "testDefinition": definition,
                       "entityLink": "<#E::table::" + table + ">",
                       "description": "External Datacon result. See outcome and severity in result details."})
        record(case["fullyQualifiedName"], result)
        cases[name] = case["id"]
    return cases
