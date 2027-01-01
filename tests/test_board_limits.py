from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/".agents/skills/wisheda/scripts"))
import board_limits as limits


class BoardLimits(unittest.TestCase):
    def setUp(self):
        self.board = dict(unit="mil", pcb="p", lines=[
            dict(id="x", a=[0,0], b=[3,4], net="D+", width=2),
            dict(id="y", a=[0,1], b=[3,1], net="D-", width=4)],
            vias=[dict(id="v", at=[10,0], diameter=4, net="D+")],
            pads=[dict(ref="U", pin=str(i), at=[i,0], net=n) for i,n in enumerate(["D+", "D-"])])
        self.rules = dict(pcb="p", classes={"usb": dict(nets=["D+", "D-"], maxSkew=2,
                                                        minWidth=2, maxLength=5, maxVias=1)})

    def test_metrics(self):
        self.assertFalse(limits.check(self.board, self.rules)["routing"])
        self.rules["classes"]["usb"].update(maxSkew=1, minWidth=3, maxLength=4, maxVias=0)
        self.assertEqual(len(limits.check(self.board, self.rules)["routing"]), 4)
        self.board["lines"].clear()
        self.assertEqual(len(limits.check(self.board, self.rules)["routing"]), 2)
        for key, value in [("maxVias", True), ("nets", ["D+", "X"]), ("maxSkew", -1)]:
            bad = deepcopy(self.rules)
            bad["classes"]["usb"][key] = value
            with self.assertRaises(ValueError):
                limits.check(self.board, bad)

    def test_changed_net_and_scope(self):
        prev = deepcopy(self.board)
        self.board["lines"].reverse()
        self.board["vias"][0]["id"] = "new"
        self.assertEqual(limits.changes(prev, self.board), [])
        self.board["lines"].pop()
        self.assertEqual(limits.changes(prev, self.board), ["D+"])
        self.board["pcb"] = "x"
        with self.assertRaises(ValueError):
            limits.check(self.board, self.rules)
        with self.assertRaises(ValueError):
            limits.changes(prev, self.board)

    def test_copper_and_space(self):
        self.rules.update(keepouts={"rf":[4,3,8,5], "hole":[11,0,12,1]},
                          volumes={"port":{"box":[0,0,0,1,1,1], "anchor":["U","1"]},
                                   "wall":{"box":[1,0,1,2,1,2]}})
        r = limits.check(self.board, self.rules)
        self.assertEqual({i[-1] for i in r["routing"]}, {"x","v"})
        self.assertFalse(r["placement"])
        self.rules["volumes"]["wall"]["box"][2] = .99
        self.assertTrue(limits.check(self.board, self.rules)["placement"])
        self.board["pads"] *= 2
        with self.assertRaises(ValueError):
            limits.check(self.board, self.rules)
