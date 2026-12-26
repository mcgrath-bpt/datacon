"""Manifest-v1 acceptance independent of Opharma, Docker and third-party packages."""

from pathlib import Path
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import replay
from reference import verify_audit


class ReplayTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        self.root, self.registry = base / "delivery", base / "contracts"
        self.root.mkdir()
        self.registry.mkdir()
        self.source = self.registry / "source.odcs.json"
        self.source.write_text(json.dumps({
            "id": "sample", "version": "1.0.0",
            "schema": [{"name": "events", "properties": [{"name": "id"}, {"name": "effective"}],
                        "customProperties": [{"property": "sourceSchemaVersion", "value": "1.0"}]}]}))
        self.batch("b001")
        self.batch("b002")
        self.prior = self.inspect()

    def batch(self, batch, data=b"id,effective\n1,2026-01-01\n", file_changes=None, **changes):
        item = dict(key=batch + ".csv", sha256=replay.sha(data), columns=["id", "effective"],
                    byte_count=len(data), row_count=1, delimiter=",", format="CSV", header=True,
                    source_entity="events", schema_version="1.0", encoding="UTF-8")
        (self.root / item["key"]).write_bytes(data)
        item.update(file_changes or {})
        manifest = dict(manifest_version="1.0", release_id="sample-1", batch_id=batch,
                        load_mode="bootstrap" if batch == "b001" else "incremental",
                        contract_id="sample", contract_version="1.0.0", contract_sha256=replay.sha(self.source.read_bytes()),
                        files=[item], available_at=f"2026-01-{batch[-2:]}T01:00:00Z",
                        as_of=f"2026-01-{batch[-2:]}T03:00:00+01:00")
        manifest.update(changes)
        raw = json.dumps(manifest).encode()
        (self.root / (batch + ".manifest.json")).write_bytes(raw)
        (self.root / (batch + ".ready.json")).write_text(json.dumps(dict(batch_id=batch, manifest_sha256=replay.sha(raw))))

    def inspect(self, previous=None):
        return replay.inspect_delivery(self.root, self.registry, 2, previous)

    def test_self_consistent_replacement_and_repaired_retry(self):
        self.batch("b002", b"id,effective\n2,2025-12-25\n")
        self.assertNotEqual(self.inspect(), self.prior)
        with self.assertRaisesRegex(ValueError, "trusted receipt"):
            self.inspect(self.prior)
        self.batch("b002")
        self.assertEqual(self.inspect(self.prior), self.prior)

    def test_registry_identity_includes_non_source_contracts(self):
        (self.registry / "other.odcs.json").write_text('{"version":"2.0.0"}')
        with self.assertRaisesRegex(ValueError, "trusted receipt"):
            self.inspect(self.prior)

    def test_marker_and_file_bytes(self):
        for suffix in ("ready.json", "manifest.json", "csv"):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                self.batch("b002")
                path = self.root / ("b002." + suffix)
                path.write_bytes(path.read_bytes() + (b" " if suffix != "ready.json" else b"{}"))
                self.inspect()

    def test_clocks_release_and_contract(self):
        for changes in (dict(as_of="2026-01-02T00:00:00Z"), dict(available_at="2026-01-02T01:00:00"),
                        dict(as_of="2026-01-01T02:00:00Z", available_at="2026-01-01T00:00:00Z"),
                        dict(load_mode="bootstrap"), dict(contract_sha256="0"*64),
                        dict(contract_version="2.0.0"), dict(release_id="other")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.batch("b002", **changes)
                self.inspect()

    def test_csv_metadata_and_header(self):
        for changes in (dict(schema_version="2.0"), dict(columns=["effective", "id"]),
                        dict(row_count=2), dict(byte_count=1), dict(row_count=True),
                        dict(key="b001.csv"), dict(key="../outside.csv")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.batch("b002", file_changes=changes)
                self.inspect()
        for data in (b"effective,id\n1,2\n", b"id,effective\n1\n"):
            with self.assertRaises(ValueError):
                self.batch("b002", data)
                self.inspect()

    def test_missing_predecessor_and_truncated_tail(self):
        with self.assertRaises(ValueError):
            replay.inspect_delivery(self.root, self.registry, 3)
        for path in self.root.glob("b001.*"):
            path.unlink()
        self.batch("b003")
        with self.assertRaises(ValueError):
            self.inspect()

    def test_duplicate_json_key_and_symlink(self):
        with self.assertRaises(ValueError):
            replay.decode(b'{"batch_id":"b001","batch_id":"b002"}')
        csv = self.root / "b002.csv"
        csv.rename(self.root.parent / "outside")
        csv.symlink_to(self.root.parent / "outside")
        with self.assertRaises(ValueError):
            self.inspect()

    def test_audit_cannot_substitute_arrival_for_cutoff(self):
        db = self.root.parent / "audit.db"
        with closing(sqlite3.connect(db)) as conn:
            conn.executescript("CREATE TABLE model_identity(release_id,contract_registry_sha256);"
                               "CREATE TABLE batch_audit(snapshot_id,release_id,manifest_sha256,as_of,available_at,status);")
            conn.execute("INSERT INTO model_identity VALUES (?,?)", ("sample-1", self.prior["registry_sha256"]))
            for b in self.prior["batches"]:
                conn.execute("INSERT INTO batch_audit VALUES (?,?,?,?,?,?)",
                             (b["batch_id"], "sample-1", b["manifest_sha256"], b["as_of"], b["available_at"], "PUBLISHED"))
            conn.commit()
            verify_audit(db, self.prior)
            conn.execute("UPDATE batch_audit SET as_of=available_at")
            conn.commit()
            with self.assertRaises(RuntimeError):
                verify_audit(db, self.prior)

    def test_cli_failure_has_no_partial_receipt(self):
        cmd = [sys.executable, str(SCRIPTS / "replay.py"), str(self.root), str(self.registry), "--expected", "2"]
        first = subprocess.check_output(cmd)
        prior = self.root.parent / "receipt.json"
        prior.write_bytes(first)
        cmd.extend(["--previous", str(prior)])
        self.assertEqual(subprocess.check_output(cmd), first)
        (self.root / "b002.ready.json").unlink()
        result = subprocess.run(cmd, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(result.stdout)
        self.assertEqual(prior.read_bytes(), first)

    def test_report_and_input_release_must_agree(self):
        from reference import verify_publication

        with self.assertRaisesRegex(RuntimeError, "release"):
            verify_publication(None, self.prior, {"release_id": "different"})
        report = {"release_id": "sample-1", "checkpoints": {
            "b001": {"hydration": {"batch": "b001", "as_of": "2026-01-02T03:00:00+01:00"}}}}
        with self.assertRaisesRegex(RuntimeError, "checkpoint"):
            verify_publication(None, self.prior, report)
