"""Exercise generic rules with synthetic supplies, analog paths and unrelated net names."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / ".agents/skills/wisheda/scripts"
sys.path.insert(0, str(SCRIPTS))
import check
from design_rules import inspect_design, load_rules


class DesignTests(unittest.TestCase):
    def setUp(self):
        self.example("power-path")

    def example(self, folder):
        root = ROOT / "examples" / folder
        self.spec, self.brief = load_rules(root/"rules.json", root/"brief.json")
        self.rows = json.loads((root/"expected.json").read_text(encoding="utf8"))

    def inspect(self, stage="pins", **kw):
        return inspect_design(self.spec, self.brief, self.rows, stage, **kw)

    def codes(self):
        return [f["code"] for f in self.inspect()["failures"]]

    def test_rule_gaps_are_bounded_advisories_and_exclude_nc(self):
        self.example("divider")
        self.spec.update(paths={"a": [["U.1", "U.2"]]}, separate={"b": ["U.3", "U.4"]},
                         power={"c": dict(sources=["U.5"], loads=["U.6"],
                                          links=[["U.7", "U.8", "forward"]])},
                         constraints={"tag": ["eq", "net", "U.9"]})
        self.brief["constraints"] = {"tag": "C"}
        self.rows = [["U", str(i), n] for i, n in enumerate(("A","A","A","B","A","B","A","B","C",""), 1)]
        self.assertNotIn("unreferencedPins", self.inspect())
        self.rows.extend(["J", str(i), "A"] for i in range(12))
        stage = self.inspect()
        self.assertEqual(stage["unreferencedPins"]["count"], 12)
        self.assertEqual(len(stage["unreferencedPins"]["examples"]), 8)
        self.assertNotIn("unreferencedPins", self.inspect("board"))
        code, result = check.combine((0, {"next": ""}), [stage], self.spec)
        self.assertEqual(code, 0)
        self.assertIn("unreferencedPins", result["next"])

    def test_paths_do_not_depend_on_net_spelling(self):
        self.example("divider")
        for row in self.rows:
            if row[2] == "VIN":
                row[2] = "任意标签"
        self.assertEqual(self.codes(), [])
        next(row for row in self.rows if row[:2] == ["J2","1"])[2] = "DETACHED"
        self.assertIn("open_path", self.codes())

    def test_bypassed_component_and_alias_short(self):
        self.example("divider")
        for row in self.rows:
            if row[2] == "SENSE":
                row[2] = "VIN"
        self.assertCountEqual(self.codes(), ["bypassed_stage","shorted_signals"])

    def test_power_direction_and_multihop(self):
        self.assertEqual(self.codes(), [])
        link = self.spec["power"]["independent"]["links"][1]
        link[2] = "both"
        issue, = self.inspect()["failures"]
        self.assertEqual(issue["pins"], ["P1.1","P2.1"])
        self.assertEqual(issue["via"], [["D1.A","D1.K"],["D2.K","D2.A"]])
        link[2] = "forward"
        self.rows[0][2] = "IN_B"
        self.assertIn("power_tie", self.codes())

    def test_single_input_cannot_bypass_declared_link(self):
        self.spec["paths"] = {}
        self.spec["power"] = {"feed": dict(sources=["P.1"], loads=["U.V"],
                                           links=[["D.A","D.K","forward"]])}
        self.spec["constraints"] = {}
        self.brief["constraints"] = {}
        self.rows = [["P","1","A"],["D","A","A"],["D","K","B"],["U","V","B"]]
        self.assertEqual(self.codes(), [])
        self.rows[2][2] = self.rows[3][2] = "A"
        self.assertEqual(self.codes(), ["bypassed_power_link"])
        self.spec["power"]["feed"]["links"] = []
        self.assertEqual(self.codes(), [])

    def test_isolation_alone_does_not_prove_forward_supply(self):
        self.spec["power"]["independent"]["links"] = []
        self.assertEqual(self.codes(), ["unpowered", "unpowered"])

    def test_missing_pin_or_nc_cannot_prove_isolation(self):
        self.rows[1][2] = ""
        self.assertIn("missing_or_nc", self.codes())
        del self.rows[1]
        self.assertIn("constraint", self.codes())
        self.assertIn("missing_or_nc", self.codes())

    def test_unlocked_limits_and_missing_evidence(self):
        self.assertEqual(len(self.inspect()["deferred"]), 2)
        self.assertEqual(self.inspect("board", spans=[32,18])["failures"], [])
        self.assertEqual(len(self.inspect("board", spans=[18.1,32.2])["failures"]), 2)
        self.assertEqual(self.inspect("board")["failures"][0]["code"], "no_measurement")
        self.brief["constraints"].update(other=4, pending=None)
        self.assertCountEqual(self.codes(), ["unmapped","pending"])

    def test_part_number_and_fixed_axes(self):
        self.spec["constraints"].update(model=["eq","mpn","D1"], axis=["ge","x_mm"])
        self.brief["constraints"].update(model="M", axis=20)
        result = self.inspect("board", parts={"D1":"N"}, spans=[18,32])
        self.assertEqual({f["rule"] for f in result["failures"]}, {"axis","model"})

    def test_identical_but_wrong_design_overrides_clean_eda(self):
        self.example("usb-uart")
        for row in self.rows:
            if row[0] == "U1" and row[1] == "1":
                row[2] = "LOCAL"
        code, result = check.combine((0, dict(report=dict(checksPassed=True, blockers=[]), next="")),
                                     [self.inspect("board")], self.spec)
        self.assertEqual(code, 1)
        self.assertFalse(result["automatedPassed"])
        self.assertFalse(result["report"]["checksPassed"])
        self.assertTrue(result["report"]["edaChecksPassed"])
        self.assertEqual(result["report"]["blockers"], ["design"])

    def test_usb_uart_wrong_assumptions_before_drawing(self):
        self.example("usb-uart")
        self.assertEqual(self.codes(), [])
        self.assertNotIn("unreferencedPins", self.inspect())
        for changes, rule, code in [
            ({"J1.B6": "USB_DM", "J1.B7": "USB_DP"}, "D+", "open_path"),
            ({"J2.1": "TX", "J2.2": "RX"}, "tx", "open_path"),
            ({"J1.B5": "CC1", "R2.1": "CC1"}, "data and rails", "shorted_signals"),
            ({"R2.2": "VBUS"}, "CC2 Rd", "open_path"),
            ({"J2.1": "TX", "R4.2": "TX"}, "data and rails", "shorted_signals"),
            ({"C4.1": "GND"}, "supply", "open_path"),
            ({"R5.1": "GND"}, "supply", "open_path"),
            ({"J1.4": ""}, "shield", "missing_or_nc"),
        ]:
            with self.subTest(changes=changes):
                rows = [[r, p, changes.get(f"{r}.{p}", n)] for r, p, n in self.rows]
                stage = inspect_design(self.spec, self.brief, rows, "pins")
                self.assertIn((rule, code), [(f["rule"], f["code"]) for f in stage["failures"]])

    def test_swapped_comparator_inputs_break_both_paths(self):
        self.example("light-switch")
        self.assertEqual(self.codes(), [])
        for row in self.rows:
            if row[0] == "U1" and row[1] in ("3", "4"):
                row[2] = "SENSE" if row[1] == "3" else "REF"
        failures = self.inspect()["failures"]
        self.assertCountEqual([(f["rule"], f["code"]) for f in failures],
                              [("sense", "open_path"), ("feedback", "open_path")])

    def test_sample_baselines_are_consistent(self):
        for folder in ("divider", "usb-uart", "power-path"):
            with self.subTest(project=folder):
                self.example(folder)
                self.assertEqual(self.codes(), [])

    def test_cli_autoload_and_bad_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def write(file, value):
                (root/file).write_text(json.dumps(value), encoding="utf8")
            def command():
                return subprocess.run([sys.executable, SCRIPTS/"check.py","pins",root/"expected.json"],
                                      capture_output=True)
            write("brief.json", self.brief)
            write("expected.json", self.rows)
            legacy = command()
            self.assertEqual(legacy.returncode, 0)
            self.assertIsNone(json.loads(legacy.stdout)["design"])
            write("rules.json", self.spec)
            result = command()
            self.assertTrue(json.loads(result.stdout)["automatedPassed"])
            self.rows[0][2] = self.rows[1][2]
            write("expected.json", self.rows)
            self.assertEqual(command().returncode, 1)
            self.spec["paths"]["bad"] = [["A.1","B.1"],["C.1","D.1"]]
            write("rules.json", self.spec)
            self.assertEqual(command().returncode, 2)
            (root/"rules.json").write_text('{"paths":{},"paths":{}}')
            self.assertEqual(command().returncode, 2)
