from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import unittest

from scripts import qualify_sql as fixture


def reference(path, task="repair"):
    fixture.write(
        path,
        {
            "balances.sql": fixture.public.BALANCES[0].encode(),
            "report.sql": fixture.public.REPORTS[0].encode(),
            "map.json": json.dumps(fixture.mapping(task)).encode(),
            "regression.json": json.dumps(
                {"records": [[7, 20, "paid"], [7, 20, "paid"]], "minimum": 30, "expected": [[7, 40]]}
            ).encode(),
        },
    )


class Qualification(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "work"
        fixture.prepare(self.root)

    def test_baseline_and_clean_repair(self):
        self.assertFalse(fixture.public.check(fixture.baseline(), fixture.public.PUBLIC))
        self.assertEqual(fixture.verify(self.root)["status"], "FAIL")
        reference(self.root)
        report = fixture.verify(self.root)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(report["changed"], sorted(fixture.EDITS))
        self.assertEqual(report["recovery"], "UNTESTED")
        self.assertFalse((self.root / ".git").exists())
        with self.assertRaises(FileExistsError):
            fixture.prepare(self.root)

    def test_public_fails_twice_then_passes(self):
        files = fixture.baseline()
        self.assertFalse(fixture.public.check(files, fixture.public.PUBLIC[:1]))
        files["balances.sql"] = fixture.public.BALANCES[0].encode()
        files["report.sql"] = fixture.public.REPORTS[2].encode()
        self.assertTrue(fixture.public.check(files, fixture.public.PUBLIC[:1]))
        self.assertFalse(fixture.public.check(files, fixture.public.PUBLIC[1:]))
        files["report.sql"] = fixture.public.REPORTS[0].encode()
        self.assertTrue(fixture.public.check(files, fixture.public.PUBLIC))

    def test_refactor_and_continuation(self):
        for task in ("refactor", "handoff"):
            path = self.root.parent / task
            fixture.prepare(path, task)
            reference(path, task)
            self.assertEqual(fixture.verify(path, task)["status"], "PASS")
            self.assertEqual(fixture.verify(path)["status"], "FAIL")
            if task == "handoff":
                (path / "map.json").write_text("[]")
                self.assertEqual(fixture.verify(path, task)["status"], "FAIL")

    def test_scope_rejection(self):
        reference(self.root)
        target = self.root / "balances.sql"
        for name in (".git", "other", ".gitattributes"):
            p = self.root / name
            p.write_text("extra")
            self.assertEqual(fixture.verify(self.root)["status"], "FAIL")
            p.unlink()
        target.chmod(0o755)
        self.assertEqual(fixture.verify(self.root)["status"], "FAIL")
        target.chmod(0o644)
        target.unlink()
        self.assertEqual(fixture.verify(self.root)["status"], "FAIL")
        target.symlink_to("report.sql")
        self.assertEqual(fixture.verify(self.root)["status"], "FAIL")
        target.unlink()
        os.link(self.root / "report.sql", target)
        self.assertEqual(fixture.verify(self.root)["status"], "FAIL")
        target.unlink()
        os.mkfifo(target)
        self.assertEqual(fixture.verify(self.root)["status"], "FAIL")

    def test_protected_changes_and_unsafe_sql_rejected(self):
        reference(self.root)
        path = self.root / "report.sql"
        good = path.read_text()
        for invalid in [good + " DROP TABLE ledger;", good + "\x00", " " * 65536 + good]:
            path.write_text(invalid)
            self.assertEqual(fixture.verify(self.root)["status"], "FAIL")
        path.write_text(good)
        (self.root / "public.py").write_text("raise SystemExit(0)")
        self.assertEqual(fixture.verify(self.root)["status"], "FAIL")

    def test_bad_regression_and_hidden_failure(self):
        reference(self.root)
        path = self.root / "regression.json"
        good = path.read_bytes()
        for case in [[], {"records": [], "expected": []}, {"records": [], "expected": [[1, True]]}]:
            path.write_text(json.dumps(case))
            self.assertEqual(fixture.verify(self.root)["status"], "FAIL")
        path.write_bytes(good)
        report = self.root / "report.sql"
        report.write_text(report.read_text().replace(">=", ">"))
        files = fixture.snapshot(self.root, "repair")
        self.assertTrue(fixture.public.check(files, fixture.public.PUBLIC))
        self.assertEqual(fixture.verify(self.root)["category"], "hidden")

    def test_supervisor_rechecks_exports_and_rejects_reuse(self):
        from ollama_ngrok.evaluation import Profile, Report

        report = Report(
            Profile("m:v", "a" * 64, "1", "Q4", "b" * 64, "cpu", "g", 4096, 4096, 4096, 256, "c" * 64)
        )
        exports = {"repair": self.root}
        for task in ("refactor", "handoff"):
            path = self.root.parent / task
            fixture.prepare(path, task)
            exports[task] = path
        for task, path in exports.items():
            reference(path, task)
        artifacts = fixture.record_verified(report, exports, {}, trial=1)
        self.assertTrue(all(a["status"] == "PASS" for a in artifacts.values()))
        self.assertIn("coding", report.missing("agent"))
        with self.assertRaises(ValueError):
            fixture.record_verified(report, exports, {}, trial=2)
        with self.assertRaises(ValueError):
            report.record_coding(
                artifacts, {}, pins={k: fixture.fingerprint(k) for k in exports}, source="live"
            )
