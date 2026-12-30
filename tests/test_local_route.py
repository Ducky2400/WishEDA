"""Local patch acceptance and recovery without an editor."""

from argparse import Namespace
from contextlib import nullcontext
import shutil
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents/skills/wisheda/scripts"))
import local_route as route
import route_choices as choices


class RouteTest(unittest.TestCase):
    def setUp(self):
        pts = [[0, 0], [10, 0], [10, 10], [20, 10]]
        lines = [
            dict(id=str(i), net="N", layer=1, width=4, locked=False, a=a, b=b)
            for i, (a, b) in enumerate(zip(pts, pts[1:]))
        ]
        self.board = dict(unit="mil", lines=lines, vias=[], pads=[], silk=[])
        self.plan = dict(
            pcb="board",
            net="N",
            box=[[0, 0], [20, 10]],
            remove=["0", "1", "2"],
            move={},
            paths=[[1, 4, [pts[0], pts[2], pts[3]]]],
        )

    def test_improvement(self):
        after, edit = route.predict(self.board, self.plan)
        delta = route.compare(self.board, after, "N")
        self.assertTrue(delta["improved"])
        self.assertFalse(route.compare(after, self.board, "N")["improved"])
        self.assertFalse(route.compare(after, after, "N")["improved"])
        after["lines"][0] = dict(after["lines"][0], width=5)
        with self.assertRaisesRegex(ValueError, "readback"):
            route.verify(route.predict(self.board, self.plan)[0], after, edit)

    def test_bounds_and_terminals(self):
        for change in [
            dict(box=[[1, 0], [20, 10]]),
            dict(net="other"),
            dict(remove=["missing"]),
            dict(paths=[[1, 4, [[0, 0], [10, 10]]]]),
            dict(paths=[[1, 5, [[0, 0], [10, 10], [20, 10]]]]),
            dict(paths=[[2, 4, [[0, 0], [10, 10], [20, 10]]]]),
            dict(paths=self.plan["paths"] + [[1, 4, [[3, 0], [6, 0]]]]),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                route.predict(self.board, dict(self.plan, **change))
        self.board["lines"][0]["locked"] = True
        with self.assertRaisesRegex(ValueError, "locked"):
            route.predict(self.board, self.plan)

    def test_via_needs_both_layers(self):
        self.board["vias"] = [dict(id="v", net="N", type=0, at=[10, 10], locked=False)]
        self.plan["move"] = {"v": [10, 10]}
        with self.assertRaisesRegex(ValueError, "both sides"):
            route.predict(self.board, self.plan)
        self.board["lines"][2]["layer"] = 2
        self.plan["paths"] = [[1, 4, [[0, 0], [10, 10]]], [2, 4, [[10, 10], [20, 10]]]]
        route.predict(self.board, self.plan)

    def test_design_blocker_stops_trial_even_with_clean_eda(self):
        report = dict(edaChecksPassed=True, checksPassed=False, blockers=["design"])
        with tempfile.TemporaryDirectory() as tmp:
            args = Namespace(expected=None, rules=None, brief=None, out=Path(tmp))
            for phase in ("before", "after"):
                session = nullcontext(("session", dict(project="project")))
                with (patch.object(route, "opened", return_value=session),
                      patch.object(route.check, "run", return_value=(1, dict(report=report))),
                      patch.object(route, "invoke") as invoke):
                    with self.assertRaisesRegex(ValueError, "design"):
                        route.inspect_board(None, args, self.plan, phase)
                    invoke.assert_not_called()
                    self.assertTrue((args.out / (phase + "-audit.json")).exists())

    def test_restore_after_partial_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "input"
            (root / "pcb").mkdir(parents=True)
            (root / "sch").mkdir()
            source = root / "entry.eprj3"
            source.write_bytes(b"original")
            args = Namespace(
                source=source,
                out=root.parent / "run",
                plan=root.parent / "edit.json",
                rules=None,
                brief=None,
            )
            route.save(args.plan, self.plan)

            def fail(entry, *_):
                entry.write_bytes(b"incomplete")
                raise RuntimeError("failed save")

            with patch.object(route, "inspect_board", side_effect=fail):
                result = route.trial(args)
            self.assertEqual(result["status"], "rolled_back")
            self.assertEqual(source.read_bytes(), b"original")
            self.assertEqual(route.inventory(root), route.inventory(args.out / "result"))
            self.assertNotEqual(route.inventory(root), route.inventory(args.out / "trial"))
            with self.assertRaises(FileExistsError):
                route.trial(args)

    def test_choices_preserve_scope_and_deduplicate(self):
        rows = choices.rank(self.board, self.plan, 1)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows, choices.rank(self.board, self.plan, 1))
        self.assertTrue(all("score" in r for r in rows))
        self.assertEqual(len({choices.fingerprint(r["plan"]) for r in rows}), 2)
        for r in rows:
            for field in ("net", "box", "remove", "pcb"):
                self.assertEqual(self.plan[field], r["plan"][field])
        self.assertEqual(list(choices.elbows([0, 0], [0, 10])), [[]])
        self.assertEqual(list(choices.elbows([0, 0], [-10, -10])), [[]])

    def test_via_slide_and_gap(self):
        self.board["lines"][2]["layer"] = 2
        self.board["vias"] = [
            dict(id="v", net="N", type=0, at=[10, 10], locked=False, diameter=4, hole=2)
        ]
        self.plan["move"] = {"v": [10, 10]}
        self.plan["paths"] = [[1, 4, [[0, 0], [10, 0], [10, 10]]], [2, 4, [[10, 10], [20, 10]]]]
        self.board["lines"].append(dict(id="other", net="B", a=[16, 0], b=[16, 20], width=2, layer=2))
        self.assertEqual(choices.via_gap(self.board, self.plan), 3)
        rows = choices.rank(self.board, self.plan, 4)
        self.assertTrue(any(r["kind"] == "via-slide" for r in rows))
        self.assertIn("clearance", next(r for r in rows if r["kind"] == "seed")["rejected"])

    def test_choice_fallback_and_no_winner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "input"
            (root / "pcb").mkdir(parents=True)
            (root / "sch").mkdir()
            source = root / "entry.eprj3"
            source.write_bytes(b"original")
            args = Namespace(
                source=source,
                plan=root.parent / "edit.json",
                rules=None,
                brief=None,
                limit=2,
                clearance=1,
            )
            route.save(args.plan, self.plan)

            def judge(t):
                self.assertEqual(t.source.read_bytes(), b"original")
                if t.out.name == "candidate-1" or case == "none":
                    return dict(status="rolled_back", verified=True, reason="failed DRC")
                t.out.mkdir()
                shutil.copytree(t.source.parent, t.out / "result")
                (t.out / "result" / source.name).write_bytes(b"second")
                predicted, _ = route.predict(self.board, route.read(t.plan))
                return dict(
                    status="improved",
                    verified=True,
                    comparison={} if case == "mismatch" else route.compare(self.board, predicted, "N"),
                )

            for case in ("next", "none", "mismatch"):
                args.out = root.parent / case
                with patch.object(route, "opened", return_value=nullcontext(("test", {}))), patch.object(
                    route, "invoke", return_value=self.board
                ), patch.object(route, "trial", side_effect=judge):
                    report = choices.run(args)
                self.assertEqual(report["selected"], 2 if case == "next" else None)
                self.assertEqual(
                    (args.out / "result" / source.name).read_bytes(),
                    b"second" if case == "next" else b"original",
                )
                self.assertEqual(source.read_bytes(), b"original")

    def test_pad_exit_offset_rotates_with_pad(self):
        self.board["pads"] = [
            dict(
                ref="P",
                pin="2",
                layer=1,
                shape=["RECT", 8, 12, 0],
                special=False,
                rotation=90,
                net="N",
                at=[0, 0],
            )
        ]

        def offset(y):
            return choices.exit_offset(
                self.board, dict(new=[dict(net="N", layer=1, a=[0, y], b=[20, y])])
            )

        self.assertEqual(offset(0), 0)
        self.assertEqual(offset(2), 0.5)

    def test_scan_pair_rejects_changed_plan_and_relaxed_gap_before_trial(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "input"
            (root / "pcb").mkdir(parents=True)
            (root / "sch").mkdir()
            source = root / "entry.eprj3"
            source.write_bytes(b"original")
            args = Namespace(
                source=source,
                plan=root.parent / "plan.json",
                snapshot=root.parent / "geometry.json",
                rules=None,
                brief=None,
                limit=1,
                clearance=2,
            )
            self.board["pcb"] = self.plan["pcb"]
            route.save(args.snapshot, self.board)
            route.save(args.plan, self.plan)
            for reason, plan, gap in [
                ("changed hotspot plan", dict(self.plan, net="other"), 2),
                ("reduced hotspot clearance", self.plan, 3),
            ]:
                args.out = root.parent / reason
                route.save(
                    root.parent / "hotspots.json", dict(selected=dict(plan=plan), clearanceMil=gap)
                )
                with patch.object(route, "opened", return_value=nullcontext(("test", {}))), patch.object(
                    route, "invoke", return_value=self.board
                ), patch.object(route, "trial") as trial:
                    with self.assertRaisesRegex(ValueError, reason):
                        choices.run(args)
                    trial.assert_not_called()
