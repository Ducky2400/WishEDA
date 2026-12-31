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
    def run_check(self, code, candidate, base=None, *extra):
        command = [sys.executable, SCRIPT, candidate]
        if base:
            command.extend(["--base", base])
        result = subprocess.run(command + list(extra), capture_output=True, encoding="utf-8")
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

    def test_unlocked_change_is_visible_and_omission_requires_explicit_withdrawal(self):
        with tempfile.TemporaryDirectory() as folder:
            base = CASES / "confirmed.json"
            candidate = Path(folder) / "proposal.json"
            proposal = json.loads(base.read_text(encoding="utf-8"))
            values = proposal["constraints"]
            values["power.load_ma"] = 150
            del values["power.input"]
            candidate.write_text(json.dumps(proposal))
            result = self.run_check(1, candidate, base)
            self.assertEqual(result["conflicts"], {"power.input":"omitted"})
            self.assertEqual(result["changed"]["power.load_ma"], {"before":100, "after":150})
            result = self.run_check(0, candidate, base, "--retire", "power.input")
            self.assertEqual(result["retired"], ["power.input"])
            for invalid in ("unknown", "power.load_ma", "board.max_width_mm"):
                self.run_check(2, candidate, base, "--retire", invalid)

    def test_origin_and_lock_changes_are_visible_even_for_unchanged_values(self):
        with tempfile.TemporaryDirectory() as folder:
            base, next_file = [Path(folder) / name for name in ("base.json", "next.json")]
            data = dict(wish="供电板", constraints={"u": 3.3, "i": 100}, locked=[],
                        sources={"u": "设计建议", "i": "用户第一轮"})
            base.write_text(json.dumps(data))
            data["constraints"]["width"] = 25
            data.update(locked=["u"], sources={"u": "用户第二轮"})
            next_file.write_text(json.dumps(data))
            delta = self.run_check(0, next_file, base)
            self.assertEqual(delta["added"], ["width"])
            self.assertEqual(delta["newLocks"], ["u"])
            self.assertEqual(delta["sourceChanges"], {
                "u": {"before": "设计建议", "after": "用户第二轮"},
                "i": {"before": "用户第一轮", "after": None}})
            for refs in ([], {"unknown": "p4"}, {"u": " "}, {"u": 3}):
                next_file.write_text(json.dumps(dict(data, sources=refs)))
                self.run_check(2, next_file)

    def test_invalid_brief(self):
        with tempfile.TemporaryDirectory() as folder:
            candidate = Path(folder) / "candidate.json"
            for values in ['{"a": 1, "a": 2}', '{"a": NaN}', '{}', '{"a": " "}']:
                with self.subTest(values=values):
                    candidate.write_text('{"wish":"test","locked":[],"constraints":' + values + '}')
                    self.assertIn("error", self.run_check(2, candidate))
