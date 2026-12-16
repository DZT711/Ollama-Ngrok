"""Audit the pinned skills lock using the real offline scanner."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from detect_secrets.settings import default_settings
from scripts.scan import findings


class LockAudit(unittest.TestCase):
    def setUp(self):
        self.lock = json.loads(Path("skills-lock.json").read_bytes())

    def audit(self, name="skills-lock.json"):
        data = json.dumps(self.lock, indent=2).encode()
        with TemporaryDirectory() as root, default_settings():
            return [f.type for f in findings(Path(root, "audit.txt"), name, data)]

    def test_only_pinned_root_lock_is_recognized(self):
        self.assertEqual(self.audit(), [])
        self.assertEqual(self.audit("other/skills-lock.json").count("Hex High Entropy String"), 2)

    def test_other_fields_still_scanned(self):
        self.lock["extra"] = "ghp_" + "x" * 36
        self.lock["other"] = "0123456789abcdef" * 4
        self.assertCountEqual(self.audit(), ["GitHub Token", "Hex High Entropy String"])

    def test_reject_changed_pin_or_source(self):
        entry = self.lock["skills"]["find-skills"]
        for key in ("source", "sourceType", "skillPath", "commit", "computedHash"):
            with self.subTest(key=key):
                original = entry[key]
                entry[key] = "0123456789abcdef" * 4
                self.assertIn("Hex High Entropy String", self.audit())
                entry[key] = original

    def test_copied_pin_is_not_ignored(self):
        self.lock["copy"] = self.lock["skills"]["find-skills"]["commit"]
        self.assertIn("Hex High Entropy String", self.audit())

    def test_modified_skill_disables_exception(self):
        from unittest.mock import patch
        with patch.object(Path, "read_bytes", return_value=b"modified skill"):
            self.assertEqual(self.audit().count("Hex High Entropy String"), 2)
