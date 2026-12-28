"""Exercise the same CLI users run, without a model or editor."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".agents/skills/wisheda/scripts/review.py"
CASES = ROOT / "examples/brief"


class ReviewTests(unittest.TestCase):
    def run_check(self, code, candidate, base=None):
        command = [sys.executable, SCRIPT, candidate]
        if base:
            command.extend(["--base", base])
        result = subprocess.run(command, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, code, result.stderr or result.stdout)
        return json.loads(result.stdout)

    def test_design_conversation(self):
        first = CASES / "initial.json"
        second = CASES / "confirmed.json"
        self.assertEqual(self.run_check(1, first)["pending"], ["power.load_ma"])
        self.assertEqual(self.run_check(0, second, first), {"pending": [], "conflicts": {}})
        report = self.run_check(1, CASES / "conflict.json", second)
        self.assertEqual(report["conflicts"], {"board.max_width_mm": "changed"})

    def test_cannot_bypass_locks(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder) / "base.json"
            candidate = Path(folder) / "candidate.json"
            data = {"wish": "保持接口朝向", "constraints": {"fixed": True}, "locked": ["fixed"]}
            base.write_text(json.dumps(data), encoding="utf-8")
            for reason, values, locks in [
                ("changed", {"fixed": 1}, ["fixed"]),
                ("unlocked", {"fixed": True}, []),
                ("removed", {"other": 1}, []),
            ]:
                with self.subTest(reason=reason):
                    data.update(constraints=values, locked=locks)
                    candidate.write_text(json.dumps(data), encoding="utf-8")
                    self.assertEqual(self.run_check(1, candidate, base)["conflicts"], {"fixed": reason})

    def test_invalid_brief(self):
        with tempfile.TemporaryDirectory() as folder:
            candidate = Path(folder) / "candidate.json"
            for values in ['{"a": 1, "a": 2}', '{"a": NaN}', '{}', '{"a": " "}']:
                with self.subTest(values=values):
                    candidate.write_text('{"wish":"test","locked":[],"constraints":' + values + '}')
                    self.assertIn("error", self.run_check(2, candidate))
