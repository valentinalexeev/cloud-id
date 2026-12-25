"""Offline smoke tests: no cloud calls, no credentials needed."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "bin" / "cloud-id"


class Smoke(unittest.TestCase):
    def test_compiles(self):
        compile(BIN.read_text(), str(BIN), "exec")

    def test_example_config_is_valid(self):
        cfg = json.loads((ROOT / "config" / "config.example.json").read_text())
        self.assertIn("primary", cfg)
        self.assertIn("breakglass", cfg)

    def test_run_refuses_without_identity(self):
        r = subprocess.run([sys.executable, "-I", str(BIN), "run"],
                           capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
