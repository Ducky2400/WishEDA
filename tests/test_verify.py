"""Use small synthetic reports, never recorded private projects."""
from argparse import Namespace
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents/skills/wisheda/scripts"))
import verify


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.report = dict(scope="board", blockers=[], schematic=dict(strict=True),
                           intentDifferences=[], uniquePins=2, layout=dict(strict=True, details=[]),
                           ratlines=0, differences=[])
        self.audit = dict(stage="board", report=self.report, expected=dict(components=1),
                          design=dict(manual={"heat":"check"}, coverage={"paths":[]},
                                      stages=[dict(deferred=["mpn"]), dict(deferred=[])]))
        self.drawing = dict(coverage=dict(components=1, pins=2, skipped=[]), issues=[])
        self.formats = [dict(file="page"+ext, summary=dict(error=0,warning=0), omitted=0)
                        for ext in (".esch2",".epcb2")]
        self.route = dict(coverage=dict(lines=1), skipped=[], issues=[])
        self.ports = dict(manual=["plug_clearance"], ports=[dict(ref="X", problems=[])])

    def assess(self, stage="board", unrouted=True):
        return verify.assess(stage, self.audit, self.drawing, self.formats, self.ports,
                             self.route if stage == "board" else None, unrouted=unrouted)

    def test_zero_ratlines_do_not_override_reversed_port(self):
        self.ports["ports"][0]["problems"] = ["inward","inset_unverified"]
        result = self.assess()
        self.assertEqual(result["stageBlockers"], ["X:inward"])
        self.assertEqual(result["missing"], ["X:inset_unverified"])
        self.assertEqual(result["status"], "blocked")
        self.assertTrue(result["pcbStrict"])

    def test_placement_can_defer_connectivity_but_not_clearance_or_schematic(self):
        self.report.update(blockers=["schematic_drc","pcb_drc","ratlines"],ratlines=5,
                           layout=dict(strict=False,details=[dict(name="Connection Error")]),
                           schematic=dict(strict=False))
        result = self.assess("placement")
        self.assertEqual(result["stageBlockers"],["schematic_drc"])
        self.assertEqual(result["later"],["pcb_drc","ratlines"])
        self.assertFalse(result["pcbStrict"])
        self.assertEqual(result["ratlines"],5)
        self.assertEqual(self.assess()["stageBlockers"],["schematic_drc","pcb_drc","ratlines"])
        self.assertIn("ratlines",self.assess("placement",unrouted=False)["stageBlockers"])
        self.report["layout"]["details"].append(dict(name="Clearance Error"))
        self.assertIn("pcb_drc",self.assess("placement")["stageBlockers"])

    def test_unchecked_evidence_cannot_be_called_a_pass(self):
        self.audit["design"]["stages"][0]["unreferencedPins"] = {"count": 1, "examples": [["J","1"]]}
        self.drawing["issues"].append(dict(code="path_gap"))
        self.route["issues"].append(dict(code="acute"))
        r = self.assess()
        self.assertEqual(r["status"],"review")
        self.assertIn("manual:heat",r["review"])
        self.assertIn("coverage:unreferencedPins",r["review"])
        self.assertIn("drawing:path_gap",r["review"])
        self.assertIn("routing_advisories",r["review"])
        self.assertNotIn("mpn",r["later"])
        self.assertEqual(r["physical"],"not_checked")
        self.audit["design"] = None
        self.assertEqual(self.assess()["status"],"incomplete")
        self.formats[0]["summary"]["error"] = 1
        self.assertEqual(self.assess()["status"],"blocked")
        self.assertEqual(self.assess()["formatBlockers"],[".esch2"])

    def test_schematic_does_not_fabricate_board_checks(self):
        with self.assertRaises(ValueError):
            self.assess("schematic")
        self.report["scope"] = self.audit["stage"] = "schematic"
        self.formats.pop()
        result = self.assess("schematic")
        self.assertIsNone(result["ratlines"])
        self.assertIsNone(result["pcbStrict"])
        self.assertIsNone(result["netlistDifferences"])

    def test_frozen_auto_discovery_and_no_in_place_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"sch").mkdir()
            source = root/"board.eprj3"
            source.touch()
            for name in ("brief","expected","rules"):
                (root/(name+".json")).write_text("{}")
            args = Namespace(stage="schematic",pcb=None,ports=None,paths=None,blocks=None,
                             expected=root/"expected.json",brief=None,rules=None,source=source,out=root/"out")
            with self.assertRaisesRegex(ValueError,"outside"), patch.object(verify,"opened") as editor:
                verify.capture(args)
            editor.assert_not_called()
            self.assertFalse(args.out.exists())
            frozen = verify.freeze(args, args.out)
            self.assertEqual(set(frozen), {"brief.json","expected.json","rules.json"})
            (root/"brief.json").write_text("changed")
            self.assertEqual(frozen,verify.inventory(args.out))
