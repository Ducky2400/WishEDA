from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents/skills/wisheda/scripts"))
import placement


class EdgePorts(unittest.TestCase):
    def setUp(self):
        self.board = dict(pcb="p", unit="mil", pads=[
            dict(ref="X2", pin=pin, at=at)
            for pin, at in [("A", [4, 2]), ("L", [2, 7]), ("R", [6, 7])]])
        self.port = dict(ref="X2", edge=[[0, 8], [8, 8]], inside=[0, 0],
                         rear=["A"], front=["L", "R"], frontInsetMil=[1, 2])

    def result(self):
        return placement.inspect(self.board, dict(pcb="p", ports=[self.port]))["ports"][0]

    def test_rotation_and_edge_order(self):
        for _ in range(4):
            self.port["edge"].reverse()
            self.assertEqual(self.result()["problems"], [])
            for x in self.port["edge"] + [p["at"] for p in self.board["pads"]]:
                x[:] = [-x[1], x[0]]

    def test_reversed_and_unverified(self):
        self.port.update(rear=["L", "R"], front=["A"])
        del self.port["frontInsetMil"]
        self.assertEqual(self.result()["problems"], ["inward", "inset_unverified"])

    def test_parallel_and_wrong_inset(self):
        self.port["edge"] = [[8, 0], [8, 10]]
        self.assertEqual(self.result()["problems"], ["off_axis", "inset_out_of_range"])

    def test_finite_edge_and_overhang(self):
        self.port.update(edge=[[5, 6], [8, 6]], frontInsetMil=[-2, -1])
        self.assertEqual(self.result()["problems"], ["outside_edge_span"])

    def test_ambiguous_inputs(self):
        for change in [dict(inside=[0, 8]), dict(edge=[[0, 1]]*2), dict(front=["?"]),
                       dict(front=["L", "L"]), dict(front=["A", "L"]),
                       dict(frontInsetMil=[2, 1]), dict(frontInsetMil=[False, 1])]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                placement.inspect(self.board, dict(pcb="p", ports=[self.port | change]))
        self.board["pads"].append(self.board["pads"][0])
        with self.assertRaisesRegex(ValueError, "ambiguous pad"):
            self.result()

    def test_wrong_board_or_unit(self):
        for change in [dict(unit="mm"), dict(pcb="q")]:
            with self.assertRaises(ValueError):
                placement.inspect(self.board | change, dict(pcb="p", ports=[self.port]))
