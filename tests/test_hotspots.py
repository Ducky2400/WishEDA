"""Synthetic topology discovery, without a project or editor."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents/skills/wisheda/scripts"))
import hotspots
from route_graph import Topology, trace_clear


def line(name, a, b, layer=1, width=2, net="N", locked=False):
    return dict(id=name, a=a, b=b, net=net, layer=layer, width=width, locked=locked)


def snapshot(*extra):
    return dict(
        pcb="board",
        unit="mil",
        pads=[],
        vias=[],
        silk=[],
        lines=[line("a", [0, 0], [20, 0]), line("b", [20, 0], [20, 20]), *extra],
    )


class Hotspots(unittest.TestCase):
    def test_keepout_blocks_shortcut(self):
        board = snapshot()
        report = hotspots.discover(board, "board", 40, set())
        report["keepouts"] = {"antenna": [8,8,12,12]}
        hotspots.select(board, report, 1, 3)
        self.assertIsNone(report["selected"])

    def test_bounded_chamfer_around_foreign_trace(self):
        board = snapshot(line("other", [8, 10], [12, 10], net="X"))
        report = hotspots.discover(board, "board", 40, set())
        hotspots.select(board, report, 1, 3, chamfer=True)
        points = report["selected"]["plan"]["paths"][0][2]
        self.assertEqual(len(points), 4)
        self.assertEqual({tuple(points[0]), tuple(points[-1])}, {(0,0), (20,20)})
        self.assertTrue(report["selected"]["preview"]["improved"])

    def test_cluster_transitive_and_layer_bridge(self):
        issues = [dict(net="N", layer=1, at=[x, 0]) for x in (0, 8, 16)]
        issues[2]["via"] = "v"
        issues.extend(
            [
                dict(net="N", layer=2, at=[16, 0], via="v"),
                dict(net="N", layer=2, at=[50, 0]),
                dict(net="X", layer=1, at=[8, 0]),
            ]
        )
        self.assertEqual([len(g) for g in hotspots.clusters(issues, 9)], [4, 1, 1])

    def test_plan_from_board(self):
        board = snapshot()
        report = hotspots.discover(board, "board", 30, set())
        hotspots.select(board, report, 2, 3)
        plan = report["selected"]["plan"]
        self.assertEqual(set(plan["remove"]), {"a", "b"})
        self.assertEqual(len(plan["paths"][0][2]), 2)
        self.assertEqual(plan["move"], {})
        self.assertTrue(report["selected"]["preview"]["improved"])
        self.assertEqual(board, snapshot())

    def test_protected_and_stale(self):
        board = snapshot()
        with self.assertRaisesRegex(ValueError, "PCB"):
            hotspots.discover(board, "wrong", 30, set())
        for radius, exclude in [(10, set()), (30, {"N"})]:
            report = hotspots.discover(board, "board", radius, exclude)
            hotspots.select(board, report, 2, 3)
            self.assertIsNone(report["selected"])
        board["lines"][1]["locked"] = True
        report = hotspots.discover(board, "board", 30, set())
        hotspots.select(board, report, 2, 3)
        self.assertIsNone(report["selected"])

    def test_stop_reasons(self):
        for reason in ("width", "branch", "locked", "pad:P.1", "via:V"):
            board = snapshot()
            if reason == "width":
                board["lines"][1]["width"] = 4
            if reason == "branch":
                board["lines"].append(line("c", [20, 0], [30, 0]))
            if reason == "locked":
                board["lines"][1]["locked"] = True
            if reason == "pad:P.1":
                board["pads"] = [
                    dict(
                        ref="P",
                        pin="1",
                        shape=["RECT", 4, 4, 0],
                        net="N",
                        layer=1,
                        rotation=0,
                        special=False,
                        at=[20, 0],
                    )
                ]
            if reason == "via:V":
                board["vias"] = [dict(id="V", net="N", diameter=4, at=[20, 0])]
            chain = Topology(board, "N", 1).chain("a", 0j, 40)
            self.assertEqual(chain["lines"], ["a"])
            self.assertIn(reason, chain["nodes"][-1]["protected"])

    def test_midspan_contacts_and_layers(self):
        for y in (0, -10):
            board = snapshot(line("tap", [10, y], [10, 10]))
            self.assertIn("implicit_contact", Topology(board, "N", 1).blocked["a"])
            board["lines"][-1]["layer"] = 2
            self.assertFalse(Topology(board, "N", 1).blocked["a"])

    def test_foreign_copper_blocks_shortcut(self):
        board = snapshot(line("other", [8, 10], [12, 10], net="X"))
        self.assertFalse(trace_clear(board, dict(new=[line("d", [0, 0], [20, 20])]), 1))
        r = hotspots.discover(board, "board", 40, set())
        hotspots.select(board, r, 1, 3)
        self.assertIsNone(r["selected"])
        self.assertEqual(r["stopReason"], "no_improvement")

    def test_rotated_foreign_pad_clearance(self):
        board = snapshot()
        board["pads"] = [
            dict(
                ref="Y",
                pin="A",
                shape=["RECT", 8, 4, 0],
                net="X",
                layer=1,
                rotation=90,
                special=False,
                at=[10, 10],
            )
        ]
        patch = dict(new=[line("new", [0, 4], [20, 4])])
        self.assertTrue(trace_clear(board, patch, 1))
        self.assertFalse(trace_clear(board, patch, 1.1))
        board["pads"][0]["shape"] = ["ELLIPSE", 8, 8]
        self.assertFalse(trace_clear(board, patch, 1.1))
        board["pads"][0]["layer"] = 2
        self.assertTrue(trace_clear(board, patch, 1.1))

    def test_unsupported_pad_prevents_plan(self):
        board = snapshot()
        board["pads"] = [dict(special=True, shape=None)]
        report = hotspots.discover(board, "board", 40, set())
        hotspots.select(board, report, 1, 4)
        self.assertIsNone(report["selected"])
        self.assertEqual(report["skipped"]["padShape"], 1)
        self.assertEqual(report["stopReason"], "incomplete_coverage")

    def test_budget_exhaustion_is_not_search_completion(self):
        board = snapshot(
            line("other", [8, 10], [12, 10], net="X"),
            line("next1", [100, 0], [120, 0], net="Z"),
            line("next2", [120, 0], [120, 20], net="Z"),
        )
        for limit, expected in [(1, "budget_exhausted"), (2, "selected")]:
            report = hotspots.discover(board, "board", 40, set())
            hotspots.select(board, report, 1, limit)
            self.assertEqual(report["stopReason"], expected)
            self.assertEqual(report["attempts"], limit)

    def test_cycle_is_not_a_two_terminal_chain(self):
        board = snapshot(line("c", [20, 20], [0, 0]))
        self.assertEqual(Topology(board, "N", 1).chain("a", 0j, 100)["blocked"], ["cycle"])

    def test_cycle_beyond_fixed_endpoints(self):
        board = snapshot(line("c", [20, 20], [0, 20]), line("d", [0, 20], [0, 0]))
        board["pads"] = [
            dict(
                ref="X",
                pin=str(i),
                shape=["ELLIPSE", 6, 6],
                net="N",
                layer=1,
                rotation=0,
                special=False,
                at=at,
            )
            for i, at in enumerate([[0, 0], [20, 20]])
        ]
        report = hotspots.discover(board, "board", 40, set())
        hotspots.select(board, report, 2, 3)
        self.assertIsNone(report["selected"])
        for l in board["lines"][2:]:
            l["layer"] = 2
        self.assertFalse(Topology(board, "N", 1).on_cycle("a"))
        board["vias"] = [
            dict(id=str(i), net="N", at=p["at"], diameter=4) for i, p in enumerate(board["pads"])
        ]
        self.assertTrue(Topology(board, "N", 1).on_cycle("a"))

    def test_changed_seed_cannot_bypass_original_branch(self):
        board = snapshot(line("tap", [0, -20], [20, 0]))
        seed = dict(
            pcb="board",
            net="N",
            box=[[0, 0], [20, 20]],
            remove=["a", "b"],
            move={},
            paths=[[1, 2, [[0, 0], [20, 20]]]],
        )
        with self.assertRaisesRegex(ValueError, "protected original junction"):
            hotspots.route_choices.rank(board, seed, 2, automatic=True)
