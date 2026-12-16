"""Check optional server dependency pins without requiring gateway imports."""
from pathlib import Path
import unittest


class GatewayDependencies(unittest.TestCase):
    def test_linux_lock_matches_test_environment_pins(self):
        def entries(path):
            raw = Path(path).read_text().replace("\\\n", " ")
            return [line.split() for line in raw.splitlines() if line and not line.startswith("#")]

        expected = entries("requirements-gateway.txt")
        locked = entries("requirements-gateway.lock")
        self.assertEqual([[pin] for pin, *_ in locked], expected)
        for pin, *hashes in locked:
            self.assertRegex(pin, r"^[a-z0-9-]+==[0-9.]+$")
            self.assertTrue(hashes)
            for digest in hashes:
                self.assertRegex(digest, r"^--hash=sha256:[0-9a-f]{64}$")
