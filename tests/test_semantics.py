from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pg_reference
import semantics
from replay import sha


class SemanticTests(unittest.TestCase):
    def setUp(self):
        self.model = dict(snapshot="b014", as_of="2026-01-14", key=["snapshot_id", "activity_key"])

    def test_join_requires_reviewed_keys_and_matching_cutoffs(self):
        models = dict(S01=self.model, S04=self.model)
        semantics.check_join(models, semantics.JOIN)
        for change in (dict(keys=["customer_key"]), dict(keys=["activity_key"]), dict(cardinality="many-to-many")):
            with self.assertRaises(ValueError):
                semantics.check_join(models, {**semantics.JOIN, **change})
        for change in (dict(snapshot="b012"), dict(as_of="2026-01-13"), dict(key=["customer_key"])):
            with self.assertRaises(ValueError):
                semantics.check_join(dict(models, S04=dict(self.model, **change)), semantics.JOIN)

    def test_duplicate_incomplete_and_mixed_activity(self):
        row = dict(snapshot_id="b014", as_of="2026-01-14", activity_key="a")
        semantics.check_grain(self.model, [row, dict(row, activity_key="b")])
        for other in (row, dict(row, activity_key=None), dict(row, snapshot_id="b012"),
                      dict(row, activity_key="b", as_of="2026-01-13")):
            with self.assertRaises(ValueError):
                semantics.check_grain(self.model, [row, other])

    def test_one_rate_per_scenario_campaign_and_snapshot(self):
        rate = dict(snapshot_id="b012", scenario="S05", scope="a")
        self.assertEqual(semantics.check_scope([rate]), rate)
        for rows in ([], [rate, rate], [rate, dict(rate, snapshot_id="b014")],
                     [rate, dict(rate, scenario="S02")], [rate, dict(rate, scope="b")]):
            with self.assertRaises(ValueError):
                semantics.check_scope(rows)

    def test_template_pin_and_cutoff_are_both_required(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "build/snowflake/02_gold_b001.sql"
            path.parent.mkdir(parents=True)
            batch = dict(batch_id="b001", as_of="2026-01-01")
            path.write_text("SET AS_OF = '2026-01-01';\nSELECT 1;")
            pin = sha(b"SET AS_OF = ?;\nSELECT 1;")
            self.assertEqual(pg_reference.reviewed_sql(root, batch, pin)[1], sha(path.read_bytes()))
            with self.assertRaises(ValueError):
                pg_reference.reviewed_sql(root, dict(batch, as_of="2026-01-02"), pin)
            path.write_text("SET AS_OF = '2026-01-01';\nSELECT 2;")
            with self.assertRaises(ValueError):
                pg_reference.reviewed_sql(root, batch, pin)
