import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import datacon
import local_pipeline
import publish
import reference


def point(batch, status):
    return {"hydration": {"as_of": batch, "batch": batch, "status": status},
            "reconciliation": {"passed": True}}


class PipelineTests(unittest.TestCase):
    def test_batch_identity_and_order(self):
        first = {"passed": True, "checkpoints": {k: point(k, "PUBLISHED") for k in ("b001", "b002")}}
        for keys in (("b002", "b001"), ("b001",), ("b001", "b003")):
            replay = {"passed": True, "checkpoints": {k: point(k, "IDENTICAL_REPLAY") for k in keys}}
            with self.assertRaises(RuntimeError):
                reference.verify_replay(first, replay, 2)
        replay = {"passed": True, "checkpoints": {k: point(k, "IDENTICAL_REPLAY") for k in first["checkpoints"]}}
        reference.verify_replay(first, replay, 2)
        replay["checkpoints"]["b001"]["hydration"]["as_of"] = "changed"
        with self.assertRaises(RuntimeError):
            reference.verify_replay(first, replay, 2)

    def test_input_change(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "public_s3/header"
            path.parent.mkdir()
            with self.assertRaises(RuntimeError):
                reference.input_hashes(root, root)
            path.write_text("a,b")
            before = reference.input_hashes(root, root)
            path.write_text("b,a")
            self.assertNotEqual(before, reference.input_hashes(root, root))

    def test_failed_checks_never_call_catalogue(self):
        with patch.object(publish, "request") as request:
            for outcome in ("ERROR", "NO_DATA", "FAIL", "ALERT", "PASS"):
                with self.assertRaises(ValueError):
                    publish.publish({"outcome": outcome, "checks": {"key": {"outcome": "FAIL"}}})
            request.assert_not_called()

    def test_error_evidence_retained_before_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pipeline.json"
            with self.assertRaises(subprocess.CalledProcessError):
                datacon.job([sys.executable, "-c", """print('{"outcome":"ERROR"}')
raise SystemExit(1)"""], None, path)
            self.assertEqual(json.loads(path.read_text()), {"outcome": "ERROR"})

    def test_no_database_needed_for_empty_or_mixed_batch(self):
        report = {"scenarios": {code: {"snapshot": "b001"} for code in ("S02", "S01", "S03", "S04", "S05")}}
        self.assertEqual(local_pipeline.warehouse({"S02": []}, report), "NO_DATA")
        self.assertEqual(local_pipeline.warehouse({"S02": [{"snapshot_id": "b002"}]}, report), "FAIL")

    def test_exact_rate_boundaries(self):
        for n, d, outcome in ((0, 0, "NO_DATA"), (1, 100, "PASS"), (2, 100, "PASS"),
                              (3, 100, "ALERT"), (-1, 100, "FAIL"), (2, 1, "FAIL")):
            self.assertEqual(local_pipeline.rate_status(n, d, 0.02), outcome)
        self.assertEqual(local_pipeline.rate_status(1, 20, 0.05), "PASS")

    def test_scope_and_reported_status_must_agree(self):
        rate = dict(scope="ALL", numerator=18, denominator=579, threshold=0.02, status="ALERT")
        self.assertEqual(local_pipeline.quality("S01", {"rates": [rate]}), "ALERT")
        for rates in ([], [rate, rate], [dict(rate, status="PASS")], [dict(rate, scope="other")]):
            self.assertEqual(local_pipeline.quality("S01", {"rates": rates}), "FAIL")

    def test_publication_refuses_masked_alert_and_incomplete_validation(self):
        path = Path(__file__).resolve().parents[1] / "docs/evidence/2026-12-26-scenarios/pipeline.json"
        with patch.object(publish, "request") as request:
            for field, value in (("quality", "PASS"), ("checks", {}), ("expected_measures", [0])):
                report = json.loads(path.read_text())
                report["scenarios"]["S01"][field] = value
                with self.assertRaises(ValueError):
                    publish.publish(report)
            request.assert_not_called()

    def test_previous_s2_report_can_still_be_published(self):
        path = Path(__file__).resolve().parents[1] / "docs/evidence/2026-12-26-s2/pipeline.json"
        with patch.object(publish, "request", return_value={"version": "2.0.5"}), \
                patch.object(publish, "version", return_value="2.0.5.1"), \
                patch.object(publish, "publish_table", return_value={"source": "a", "target": "b"}):
            result = publish.publish(json.loads(path.read_text()))
        self.assertEqual(result["target"], "b")
        self.assertNotIn("scenarios", result)
