"""Synthetic geometry invariants, independent of the demonstration projects."""

from argparse import Namespace
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / ".agents/skills/wisheda/scripts"
sys.path.insert(0, str(SCRIPTS))
import routing


def trace(a, b, layer=1, net="N", width=4):
    return dict(a=a, b=b, layer=layer, net=net, id=f"{a}:{b}", width=width)


def via(x=0, y=0):
    return dict(id=f"V{x}:{y}", type=0, net="N", at=[x, y], diameter=10, hole=4)


def pad(at=(0, 0), rotation=0, shape=("RECT", 20, 10, 0), net="N"):
    return dict(at=at, rotation=rotation, shape=shape, layer=1, special=False, ref="X", pin="A", net=net)


def audit(lines=(), vias=(), pads=(), silk=(), **kwargs):
    options = dict(via_gap=8, short_widths=1, branch_diameters=1)
    options.update(kwargs)
    return routing.review(
        dict(unit="mil", lines=list(lines), vias=list(vias), pads=list(pads), silk=list(silk)),
        Namespace(**options),
    )


class RoutingTests(unittest.TestCase):
    def test_rotated_pad_clearance_is_copper_edge_not_center(self):
        for angle, at in [(90, (16, 0)), (0, (0, -16)), (180, (0, 16))]:
            (issue,) = audit(vias=[via(*at)], pads=[pad(rotation=angle, net="OTHER")])["issues"]
            self.assertEqual((issue["edgeMil"], issue["holeGapMil"]), (6, 9))
            self.assertEqual(issue["padNet"], "OTHER")
        self.assertFalse(audit(vias=[via(0, 18)], pads=[pad()])["issues"])

    def test_capsule_circle_and_drill_in_pad(self):
        for shape in [("ELLIPSE", 10, 10), ("OVAL", 20, 10)]:
            report = audit(vias=[via(0, 6)], pads=[pad(shape=shape)])
            self.assertEqual(report["issues"][0]["code"], "drill_pad")
            self.assertEqual(report["issues"][0]["holeGapMil"], -1)
        self.assertEqual(
            audit(vias=[via(20, 0)], pads=[pad(shape=("OVAL", 20, 10))])["issues"][0]["edgeMil"], 5
        )

    def test_polygon_already_transformed_and_unknown_shape_skipped(self):
        poly = ("POLYGON", [10, 10, "L", 30, 10, 30, 20, 10, 20, 10, 10])
        report = audit(
            vias=[via(20, 12), via(41, 15)], pads=[pad(shape=poly, rotation=90), pad(shape=("ARC",))]
        )
        self.assertEqual(report["byCode"], {"drill_pad": 1, "via_pad": 1})
        self.assertEqual(report["skipped"], {"padShape": 1})

    def test_tee_in_middle_of_unsplit_line_near_via(self):
        trunk = trace((-20, 0), (20, 0))
        branch = trace((0, 20), (0, 0))
        clean = audit([trunk, branch])
        self.assertEqual(clean["counts"]["branches"], 1)
        self.assertFalse(clean["issues"])
        r = audit([trunk, branch], [via(4, 0)], [pad((4, -17), net="B")])
        self.assertCountEqual(r["clusters"][0]["codes"], ["via_pad", "branch_near_via"])
        self.assertEqual(r["issues"][0]["arms"], 3)
        self.assertTrue(r["issues"][0]["insideCopperDisk"])
        self.assertNotIn("right_angle", r["byCode"])
        self.assertEqual(audit([trunk, branch], [via(12, 0)])["byCode"], {"trace_stub": 1})

    def test_angle_uses_outgoing_rays_and_respects_layer_and_net(self):
        first = trace((30, 0), (0, 0))
        for other, code in [
            ((20, 20), "acute"),
            ((0, -20), "right_angle"),
            ((-20, 20), None),
            ((-20, 0), None),
        ]:
            r = audit([first, trace((0, 0), other)])
            self.assertEqual([i["code"] for i in r["issues"]], [code] if code else [])
        self.assertFalse(
            audit([first, trace((0, 0), (0, 20), layer=2), trace((0, 0), (0, 20), net="B")])["issues"]
        )

    def test_rectangular_corner_and_internal_fragments(self):
        r = audit(
            [trace((0, 0), (20, 10)), trace((0, 0), (1, 0)), trace((14, 10), (16, 10))], pads=[pad()]
        )
        self.assertEqual(r["byCode"], {"pad_corner": 1, "short_segment": 1})
        self.assertEqual(r["counts"]["internalShort"], 1)
        self.assertFalse(audit([trace((30, 0), (0, 0))], pads=[pad()])["issues"])
        self.assertNotIn("pad_corner", audit([trace((0, 0), (20, 10), layer=2)], pads=[pad()])["byCode"])

    def test_close_vias_only_on_same_net_direct_segment(self):
        lines = [trace((0, 0), (18, 0))]
        self.assertIn("close_via_pair", audit(lines, [via(), via(18)])["byCode"])
        self.assertFalse(audit(lines, [via(), dict(via(18), net="B")])["issues"])

    def test_silk_respects_side_and_does_not_flag_masked_tracks(self):
        t = dict(text="test", box=dict(minX=-2, minY=-2, maxX=2, maxY=2), layer=3)
        self.assertEqual(audit(silk=[t], pads=[pad()])["byCode"], {"silk_pad_box": 1})
        self.assertEqual(audit(silk=[t], vias=[via()])["byCode"], {"silk_hole_box": 1})
        self.assertFalse(
            audit([trace((-30, 0), (30, 0))], pads=[pad()], silk=[dict(t, layer=4)])["issues"]
        )

    def test_open_spur_respects_terminals(self):
        lines = [trace((-40, 0), (40, 0)), trace((0, 0), (0, 40))]
        self.assertEqual(audit(lines, pads=[pad((-40, 0))])["byCode"], {"trace_stub": 1})
        self.assertFalse(audit(lines, pads=[pad((0, 40))])["issues"])

    def test_overlap_partial_and_reversed(self):
        a = trace((0, 0), (40, 0))
        for b in [trace((40, 0), (0, 0)), trace((10, 0), (50, 0))]:
            self.assertEqual(audit([a, b])["byCode"], {"trace_overlap": 1})
        self.assertFalse(audit([a, trace((40, 0), (60, 0))])["issues"])

    def test_cycle_through_split_trunk_and_two_vias(self):
        top = trace((-10, 0), (50, 0))
        bottom = trace((0, 0), (40, 0), layer=2)
        self.assertNotIn("trace_cycle", audit([top, bottom], [via()])["byCode"])
        self.assertEqual(audit([top, bottom], [via(), via(40)])["byCode"]["trace_cycle"], 1)

    def test_cli_distinguishes_advisory_from_invalid(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "geometry.json"
            cmd = [sys.executable, SCRIPTS / "routing.py", "--snapshot", path]
            for line, code in [
                (trace((0, 0), (20, 0)), 0),
                (trace((0, 0), (1, 0)), 1),
                (trace((0, 0), (0, 0)), 2),
            ]:
                path.write_text(json.dumps(dict(unit="mil", lines=[line], pads=[], silk=[], vias=[])))
                self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, code)
            with self.assertRaises(ValueError):
                audit(via_gap=float("nan"))
