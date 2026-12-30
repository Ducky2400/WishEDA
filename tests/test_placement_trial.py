from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from argparse import Namespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents/skills/wisheda/scripts"))
import placement_trial as trial


class Trial(unittest.TestCase):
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
