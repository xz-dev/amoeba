"""Offline smoke checks using only the pinned Lean distribution and its Init."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
PIN = (HERE / "lean-toolchain").read_text(encoding="utf-8").strip()
ORIGIN, VERSION = PIN.split(":v")
ELAN_HOME = Path(os.environ.get("ELAN_HOME", Path.home() / ".elan")).resolve()
# Bypass the elan proxy: a missing toolchain must never trigger a download.
INSTALL = f"{ORIGIN.replace('/', '--')}---v{VERSION}"
LEAN = ELAN_HOME / "toolchains" / INSTALL / "bin/lean"


class LeanSmokeTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/var/tmp")))

    def run_lean(self, *args, executable=LEAN):
        return subprocess.run(
            [executable, *args], cwd=self.work, env={"TMPDIR": self.work},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
        )

    def test_pinned_version(self):
        result = self.run_lean("--version")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(f"Lean (version {VERSION},", result.stdout)

    def test_definition_and_proof(self):
        result = self.run_lean("-R", HERE, "-o", "Smoke.olean", HERE / "Smoke.lean")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertTrue((self.work / "Smoke.olean").is_file())
        self.assertIn("'step_zero' does not depend on any axioms", result.stdout)

    def test_invalid_proof(self):
        result = self.run_lean("-R", HERE, HERE / "Invalid.lean")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("Invalid.lean:1:", result.stdout)
        self.assertIn("error: Tactic `rfl` failed", result.stdout)

    def test_missing_executable(self):
        with self.assertRaises(FileNotFoundError):
            self.run_lean("--version", executable=self.work / "lean")
