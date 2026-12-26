import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import acceptance
import qualify_budget
import releases


class CleanTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.source = self.base / "dirty project"
        self.source.mkdir()
        self.git("init", "-q")
        (self.source / "datacon.lock.json").write_text("{}")
        self.git("add", ".")
        self.git("commit", "-qm", "Initial pin")
        self.revision = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "commit.gpgsign=false", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                                        *args], cwd=self.source, text=True).strip()

    def checkout(self):
        return acceptance.checkout(self.source, self.revision, self.base / "new", acceptance.environment())

    def test_uses_commit_and_preserves_retained_changes(self):
        (self.source / "datacon.lock.json").write_text("changed")
        for path in ("personal_only.py", ".venv", "node_modules"):
            (self.source / path).write_text("dirty")
        before = self.git("status", "--porcelain")
        pin = self.checkout()
        self.assertEqual(pin.read_text(), "{}")
        self.assertEqual({p.name for p in pin.parent.iterdir()}, {".git", "datacon.lock.json"})
        self.assertEqual(self.git("status", "--porcelain"), before)

    def test_committed_overlay_is_rejected(self):
        (self.source / "node_modules").mkdir()
        (self.source / "node_modules/lib.js").write_text("local")
        self.git("add", "-f", "node_modules")
        self.git("commit", "-qm", "Invalid overlay")
        self.revision = self.git("rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "overlays"):
            self.checkout()

    def test_non_committed_pin_cannot_substitute_for_missing_pin(self):
        self.git("rm", "--cached", "datacon.lock.json")
        self.git("commit", "-qm", "Remove pin")
        self.revision = self.git("rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "regular datacon"):
            self.checkout()

    def test_no_host_package_or_compose_overrides(self):
        names = ["NODE_PATH", "PYTHONPATH", "VIRTUAL_ENV", "COMPOSE_FILE", "DATACON_PYTHON", "PGHOST"]
        with patch.dict(os.environ, dict.fromkeys(names, "overlay")):
            self.assertFalse(set(names) & acceptance.environment().keys())

    def test_failure_stays_red_and_evidence_is_not_overwritten(self):
        args = type("Args", (), {"output": self.base / "results", "delivery": self.source})
        with patch.object(acceptance, "execute", side_effect=subprocess.CalledProcessError(2, ["private"])):
            with self.assertRaises(releases.ReleaseError):
                acceptance.handle(args)
        proof = (args.output / "acceptance.json").read_text()
        self.assertFalse(json.loads(proof)["passed"])
        self.assertNotIn("private", proof)
        with self.assertRaises(releases.ReleaseError):
            acceptance.handle(args)


class BudgetTests(unittest.TestCase):
    def test_limits_and_kernel_counters_fail_closed(self):
        with tempfile.TemporaryDirectory() as path:
            root = Path(path)
            files = {"cpu.max": "200000 100000", "memory.max": "4294967296", "memory.swap.max": "0",
                     "memory.events": "oom 0\noom_kill 0", "memory.peak": "1024"}
            for name, value in files.items():
                (root / name).write_text(value)
            qualify_budget.validate_limits(root)
            self.assertEqual(qualify_budget.counters(root)["peak_bytes"], 1024)
            for name, value in (("cpu.max", "max 100000"), ("memory.max", "4294967297"),
                                ("memory.swap.max", "1"), ("memory.peak", "0"),
                                ("memory.events", "oom 1\noom_kill 0")):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    (root / name).write_text(value)
                    qualify_budget.validate_limits(root)
                    qualify_budget.counters(root)
                (root / name).write_text(files[name])
