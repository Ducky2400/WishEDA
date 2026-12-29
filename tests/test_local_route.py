"""Local patch acceptance and recovery without an editor."""

from argparse import Namespace
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents/skills/wisheda/scripts"))
import local_route as route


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
