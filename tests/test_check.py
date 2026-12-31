"""Exercise the guided entry point without a live editor."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".agents/skills/wisheda/scripts"))
import check

EXPECTED = ROOT / "examples/usb-uart/expected.json"


class CheckTests(unittest.TestCase):
    def test_offline_uart(self):
        result = subprocess.run([sys.executable, check.__file__, "pins", EXPECTED],
                                capture_output=True, check=True)
        pins = json.loads(result.stdout)["expected"]
        self.assertEqual((pins["components"], pins["pins"]), (14, 56))
        self.assertEqual(pins["nc"], [["J1", "A8"], ["J1", "B8"], ["U1", "4"], ["U2", "4"]])
        self.assertEqual(pins["singletons"], [])

    def test_report_keeps_full_details_and_preserves_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            report = folder/"report.json"
            def run(source, target, code):
                proc = subprocess.run([sys.executable, check.__file__, "pins", source, "--report", target],
                                      capture_output=True)
                self.assertEqual(proc.returncode, code, proc.stderr or proc.stdout)
                return json.loads(proc.stdout)
            brief = run(EXPECTED, report, 0)
            original = report.read_bytes()
            self.assertEqual(brief["manual"], len(json.loads(original)["design"]["manual"]))
            self.assertNotIn("design", brief)
            run(EXPECTED, report, 2)
            self.assertEqual(report.read_bytes(), original)
            pins = folder/"expected.json"
            rows = json.loads(EXPECTED.read_bytes())
            next(r for r in rows if r[:2] == ["R2","2"])[2] = "VBUS"
            pins.write_text(json.dumps(rows))
            self.assertEqual(run(pins, folder/"plain.json", 0)["rules"], "not_checked")
            for name in ("rules.json", "brief.json"):
                (folder/name).write_bytes(EXPECTED.with_name(name).read_bytes())
            failed = run(pins, folder/"error.json", 1)
            self.assertEqual(failed["firstFailure"], "pins")
            self.assertIn("CC2 Rd", failed["next"])
            self.assertGreater(failed["failures"], 0)

    def test_singletons_are_advisory_and_duplicates_invalid(self):
        row = ["U1", "1", "VIN"]
        self.assertEqual(check.inspect_pins([row])["singletons"], ["VIN"])
        for bad in ([], [row, row], [["U1", 1, "VIN"]], [["U1", "1", None]], [row[:2]]):
            with self.assertRaises(ValueError):
                check.inspect_pins(bad)

    def test_missing_identity_does_not_open_editor(self):
        with patch.object(check.subprocess, "run") as invoke:
            with self.assertRaises(ValueError):
                check.run(check.argparse.Namespace(expected=EXPECTED, stage="board",
                                                   project=None, session="test"))
            invoke.assert_not_called()

    def test_board_requires_proof_even_when_outer_call_succeeds(self):
        clean = dict(strict=True, details=[])
        r = dict(scope="board", checksPassed=True, blockers=[], intentDifferences=[],
                 schematic=clean, uniquePins=2, layout=clean, ratlines=0, differences=[],
                 overlap=dict(checkedCount=1, overlaps=[], uncheckedComponents=[]))
        pins = dict(pins=2, components=1)

        def evaluate(**changes):
            return check.evaluate(dict(ok=True, value={**r, **changes}), "board", pins)

        self.assertEqual(evaluate()[0], 0)
        for bad in (dict(scope="schematic"), dict(intentDifferences=None), dict(uniquePins=1),
                    dict(ratlines=1), dict(blockers=["netlist"]), dict(checksPassed=1)):
            with self.assertRaises(ValueError):
                evaluate(**bad)
        code, result = evaluate(checksPassed=False, blockers=["intent", "pcb_drc"],
                                intentDifferences=[dict(pin=["U1", "1"], expected="VIN", schematic="GND")])
        self.assertEqual(code, 1)
        self.assertTrue(result["next"].startswith(check.ACTIONS["intent"]))
        self.assertEqual(result["report"]["intentDifferences"][0]["pin"], ["U1", "1"])
