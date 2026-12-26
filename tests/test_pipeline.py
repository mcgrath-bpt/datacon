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
        report = {"semantic": {}, "snapshot": "b001"}
        self.assertEqual(local_pipeline.warehouse([], report), "NO_DATA")
        self.assertEqual(local_pipeline.warehouse([{"snapshot_id": "b002"}], report), "FAIL")
