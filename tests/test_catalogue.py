import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import catalogue_api
import catalogue_assets
import catalogue_quality
import datacon
import semantics


class CatalogueTests(unittest.TestCase):
    def test_remote_origin_requires_explicit_https(self):
        for origin in ("", "http://example.org", "https://a@b", "https://a/redirect", "https://a?q",
                       "https://a#fragment", "https://a b"):
            with self.assertRaises(ValueError):
                catalogue_api.remote_origin(origin)
        self.assertEqual(catalogue_api.remote_origin("https://example.org:8585/"), "https://example.org:8585")

    def test_legacy_volume_credentials_are_never_rotated(self):
        with tempfile.TemporaryDirectory() as path:
            state = Path(path)
            (state / "catalogue_password").write_text("fixture")
            with self.assertRaises(datacon.DataconError):
                datacon.catalogue_keys("unit", state, {})
            self.assertFalse((state / "catalogue_private").exists())

    def test_history_retains_outcomes(self):
        report = {"run": "sample", "finished": "2026-12-26T02:01:00+01:00", "reference": "rev"}
        for outcome, expected in (("PASS", "Success"), ("ALERT", "Failed"), ("FAIL", "Failed"),
                                  ("ERROR", "Aborted"), ("NO_DATA", "Aborted")):
            event, = catalogue_quality.observations(dict(report, outcome=outcome))
            value = json.loads(event[2]["result"])
            self.assertEqual(event[2]["testCaseStatus"], expected)
            self.assertEqual(value["outcome"], outcome)
            self.assertEqual(value["revision"], "rev")
            self.assertEqual(value["severity"], {"PASS": "info", "ALERT": "warning"}.get(outcome, "error"))

    def test_retry_after_lost_acknowledgement_and_conflicting_history(self):
        result = dict(timestamp=1000, testCaseStatus="Success", result="fixture")
        rows = []

        def api(method, path, body=None):
            if method == "GET":
                return {"data": rows}
            rows.append(body)
            raise TimeoutError

        with patch.object(catalogue_quality, "request", side_effect=api):
            with self.assertRaises(TimeoutError):
                catalogue_quality.record("qualified.case", result)
            catalogue_quality.record("qualified.case", result)
            with self.assertRaises(ValueError):
                catalogue_quality.record("qualified.case", dict(result, result="changed"))
        self.assertEqual(rows, [result])

    def test_ui_annotations_and_additional_owners_survive(self):
        table = dict(id="1", description="UI note", tags=[{"tagFQN": "Custom.foo"}],
                     owners=[{"id": "existing"}], columns=[{"name": "a", "dataType": "TEXT"}])
        with patch.object(catalogue_assets, "request", side_effect=[
                table, None, dict(table, owners=table["owners"] + [{"id": "new"}])]) as request:
            catalogue_assets.asset("a.b.c", "asset", {"a": "text"}, "Git note", "new")
            changes = request.call_args_list[1].args[2]
            self.assertEqual([c["path"] for c in changes], ["/owners"])
            self.assertEqual([o["id"] for o in changes[0]["value"]], ["existing", "new"])

    def test_unknown_odcs_fields_are_visible(self):
        prop = dict(name="id", logicalType="string", businessName="ID", classification="synthetic", future=True)
        obj = dict(name="a", physicalName="raw_a", properties=[prop], futureObject=True)
        doc = dict(schema=[obj], team={"name": "team"}, futureContract=True)
        mapped = semantics.catalogue_mapping(dict(source=doc, consumption=doc))["source"]
        self.assertIn("futureContract", mapped["unmapped"])
        self.assertIn("futureObject", mapped["objects"]["raw_a"]["unmapped"])
        self.assertIn("future", mapped["objects"]["raw_a"]["columns"]["id"]["unmapped"])
