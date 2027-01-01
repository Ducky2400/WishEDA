from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents/skills/wisheda/scripts"))
import floorplan as f
import search_placement


class Floorplan(unittest.TestCase):
    def setUp(self):
        self.snapshot = dict(unit="mil", pcb="p", pads=[
            dict(ref=ref, pin="1", at=[x, 5], shape=["RECT",2,2], net="N",
                 layer=1, rotation=0, special=False)
            for ref,x in zip("ABC", [3,10,17])])
        self.plan = dict(pcb="p", board=[0,0,22,20], gap=1, movable=["B","C"],
                         links=[[["A","1"],["C","1"],2]], ports=[],
                         cases={"old":{}, "clear":{"B":[0,5,0]}, "close":{"C":[-5,0,0]}})

    def test_tradeoff_and_rejection(self):
        r = f.compare(self.snapshot,self.plan)
        self.assertEqual(r["cases"]["old"]["obstructed"],1)
        self.assertEqual(r["cases"]["clear"]["weighted"],28)
        self.assertEqual(r["cases"]["close"]["issues"],[["spacing","B","C"]])
        self.assertEqual(r["ranked"],["clear","old"])
        self.assertEqual(set(r["shortlist"]),{"clear","old"})  # trade HPWL for clear path
        self.plan["cases"]["better"] = {"B":[0,3,0],"C":[-6,0,0]}
        self.assertEqual(f.compare(self.snapshot,self.plan)["shortlist"],["better"])

    def test_search_follows_plug(self):
        self.plan["cases"] = {"old": {}, "close": {"C": [-5,0,0]}}
        self.plan["movable"] = ["C"]
        self.plan["volumes"] = {"plug": {"anchor":["C","1"], "box":[-1,0,0,1,4,2]},
                                "wall": {"box":[16,5,0,18,10,1]}}
        result = search_placement.search(self.snapshot, self.plan, 3, 2)
        report = f.compare(self.snapshot, result)
        self.assertTrue(report["ranked"][0].startswith("search-"))
        self.assertEqual(len(self.plan["cases"]), 2)
        for name in report["ranked"]:
            self.assertEqual(list(result["cases"][name]), ["C"])
        self.plan["cases"]["turn"] = {"C":[0,0,90]}
        with self.assertRaises(ValueError):
            f.compare(self.snapshot, self.plan)
        with self.assertRaises(ValueError):
            search_placement.search(self.snapshot, self.plan, -1, 2)

    def test_critical_link_limit_precedes_score(self):
        self.plan["links"][0].append(10)
        self.plan["cases"]["short"] = {"B":[0,4,0],"C":[-4,0,0]}
        r = f.compare(self.snapshot,self.plan)
        self.assertEqual(r["ranked"],["short"])
        self.assertEqual(r["cases"]["clear"]["issues"][0][0],"link_too_long")
        self.plan["links"][0][-1] = 0
        with self.assertRaises(ValueError):
            f.compare(self.snapshot,self.plan)

    def test_outside_keepout_and_body(self):
        self.plan.update(keepouts=[[9,9,11,11]], bodies={"C":[14,3,21,7]})
        self.plan["cases"]["edge"] = {"C":[2,0,0]}
        r = f.compare(self.snapshot,self.plan)
        self.assertEqual(r["ranked"],["old"])
        self.assertEqual(r["cases"]["edge"]["issues"],[["outside","C"]])
        self.plan["keepouts"] = [[0,0,22,20]]
        self.assertEqual(f.compare(self.snapshot,self.plan)["shortlist"],[])

    def test_port_rotation_and_pending(self):
        self.snapshot["pads"].append(self.snapshot["pads"][-1] | dict(pin="2",at=[17,9]))
        self.plan["ports"] = [dict(ref="C",front=["1"],rear=["2"],edge=[[0,20],[22,20]],inside=[5,5])]
        self.plan["cases"]["flip"] = {"C":[0,0,180]}
        r = f.compare(self.snapshot,self.plan)
        self.assertEqual(r["ranked"],["flip"])
        self.assertEqual(r["cases"]["flip"]["pending"],[["inset_unverified","C"]])
        self.assertTrue(r["visualReviewRequired"])

    def test_invalid_inputs_and_escaping(self):
        for change in [dict(pcb="other"),dict(movable=[]),dict(gap=-1),dict(links=[]),
                       dict(cases={"a":{},"b":{"B":[0,0,17]}})]:
            with self.assertRaises(ValueError):
                f.compare(self.snapshot,self.plan | change)
        self.plan["cases"]["<script>"] = {}
        self.assertNotIn("<script>",f.preview(self.plan,f.compare(self.snapshot,self.plan)))
        self.snapshot["pads"][-1]["net"] = "X"
        with self.assertRaisesRegex(ValueError,"check link"):
            f.compare(self.snapshot,self.plan)
