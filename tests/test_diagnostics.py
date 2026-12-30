import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/wisheda/scripts"))
from comparator import analyze
from format_report import summarize


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        folder = ROOT / "examples/light-switch"
        self.model, self.rows = [
            json.loads((folder / f).read_text(encoding="utf-8-sig"))
            for f in ("analog.json", "expected.json")
        ]

    def test_feedback_and_edges(self):
        result = analyze(self.model, self.rows)
        self.assertTrue(result["passed"])
        self.assertEqual(result["cornerCount"], 16)
        self.assertAlmostEqual(result["risingOhm"]["nominal"], 11000)
        self.assertAlmostEqual(result["fallingOhm"]["nominal"], 100000 / 11)
        self.model["risingOhmOutput"] = "low"
        self.assertEqual(analyze(self.model, self.rows)["reason"], "opposite_polarity")
        self.model["sensor"].reverse()
        self.model["pins"].update(plus="U1.4", minus="U1.3")
        self.assertEqual(analyze(self.model, self.rows)["reason"], "negative_feedback")

    def test_sensor_on_positive_input(self):
        self.model["sensor"] = ["J2.1", "U1.3"]
        self.model["resistors"] = [
            ["R3.1", "R3.2", 100000, 0],
            ["R2.1", "R2.2", 10000, 0],
            ["R4.1", "R4.2", 10000, 0],
            ["R1.1", "R1.2", 10000, 0],
        ]
        for row in self.rows:
            if row[:2] == ["R1", "2"]:
                row[2] = "SENSE"
        self.model["risingOhmOutput"] = "low"
        self.assertTrue(analyze(self.model, self.rows)["passed"])

    def test_invalid_link_and_missing_feedback(self):
        self.model["resistors"].pop(2)
        self.assertFalse(analyze(self.model, self.rows)["passed"])
        self.model["resistors"][0][2] = 0
        with self.assertRaises(ValueError):
            analyze(self.model, self.rows)

    def test_truncated_strict_report(self):
        item = dict(code="SCHEMA_TYPE", severity="error", message="bad", field="display")
        data = dict(ok=False, summary=dict(error=3, warning=0, info=0), problems=[item, item])
        report = summarize(data)
        self.assertFalse(report["strictPassed"])
        self.assertEqual(report["omitted"], 1)
        self.assertEqual(report["groups"][0]["count"], 2)
        data["ok"] = True
        with self.assertRaises(ValueError):
            summarize(data)
