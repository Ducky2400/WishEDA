from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from argparse import Namespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents/skills/wisheda/scripts"))
import placement_trial as trial


class Trial(unittest.TestCase):
    def test_silk_body_text_and_outline(self):
        def label(name,x):
            return dict(text=name,layer=3,box=dict(minX=x,maxX=x+3,minY=2,maxY=3))
        g = dict(silk=[label("one",2),label("two",4),label("edge",9)])
        self.assertEqual(trial.silk_review(g,dict(boxes={"X":[[1,1],[4,4]]}),dict(board=[0,0,10,10])),
                         [["one","X"],["two","text:one"],["edge","outside_board"]])

    def test_pin_legend_requires_unique_matching_net(self):
        item = dict(text="IN",at=[2,3],size=32,width=5,pin=["X","1","INPUT"])
        pad = dict(ref="X",pin="1",net="INPUT")
        trial.validate_legends([item],dict(pads=[pad]))
        for pads in [[],[pad,pad],[pad|dict(net="OTHER")]]:
            with self.assertRaises(ValueError):
                trial.validate_legends([item],dict(pads=pads))
        with self.assertRaises(ValueError):
            trial.validate_legends([item|dict(size=-1)],dict(pads=[pad]))

    def test_readback_and_stale_copper(self):
        p = dict(ref="X",pin="1",net="A",layer=1,at=[1,2])
        q = p | dict(at=[2,4])
        before = dict(pads=[p])
        after = dict(pads=[q],lines=[],vias=[])
        transforms = {"X":[4,3,90]}
        self.assertEqual(trial.verify(before,after,transforms),0)
        for change in [dict(pads=[]), dict(pads=[p]), dict(pads=[q|dict(net="B")]),
                       dict(lines=[1]),dict(vias=[1])]:
            with self.assertRaises(ValueError):
                trial.verify(before,after|change,transforms)

    def test_only_unrouted_connections_are_expected(self):
        def errors(*names):
            return trial.placement_errors(dict(layout=dict(strict=False,details=[dict(name=n) for n in names])))
        self.assertEqual(errors("Connection Error"),[])
        self.assertEqual(errors("Clearance Error","Connection Error"),["Clearance Error"])
        self.assertTrue(errors())

    def test_fresh_attempt_and_stop(self):
        for final in ["review","reject"]:
            with TemporaryDirectory() as tmp:
                root = Path(tmp)
                args = Namespace(cases=["a","b"])
                def run(opts,source,out,plan,baseline):
                    out.mkdir()
                    return dict(status="reject" if opts.case=="a" else final)
                with (patch.object(trial,"inputs",return_value=(None,root,{},{})),
                      patch.object(trial,"attempt",side_effect=run)):
                    result = trial.trial(args)
                self.assertEqual(result["status"],"review" if final=="review" else "rollback")
                self.assertEqual(len(result["history"]),2)
